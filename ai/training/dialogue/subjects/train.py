import argparse
import json
import random
from collections import Counter
from dataclasses import replace
from pathlib import Path
from time import perf_counter

import numpy as np

from ai.dialogue.replay import MODES, initialize
from ai.dialogue.subjects import Subjects, terms
from ai.model import network
from ai.runtime import Model
from ai.schema import TAGS
from ai.training.corpus import DATA, normalized
from ai.training.dialogue.replay.train import encode, mask_subjects
from ai.training.dialogue.subjects.data import build, examples
from ai.training.dialogue.tracking.train import batches, mask_lexicon
from ai.training.metadata import corpus_digest, digest, peak_memory_bytes


def transfer(previous, rows, rng):
    vocab = terms(rows)
    params = initialize(len(vocab), rng)
    for name in params:
        if name != "embedding":
            params[name][:] = previous.params[name]
    for key, idx in vocab.items():
        if key in previous.vocab:
            params["embedding"][idx] = previous.params["embedding"][previous.vocab[key]]
    return Subjects(params, vocab)


def unseen_features(row, rng):
    tokens = []
    for token, label in zip(row.tokens, row.example.tags, strict=True):
        word = token.value
        p = 0.86 if label.endswith("-subject") else 0.09 if label == "O" else 0
        if word.isalpha() and len(word) >= 4 and rng.random() < p:
            length = len(word) - rng.choice((1, 2, 2, 3))
            root = "".join(
                rng.choice("бвгдзклмнпрстфх" if i % 2 == 0 else "аеёиоуыэюя") for i in range(length)
            )
            token = replace(token, value=root + word[length:])
        tokens.append(token)
    return replace(row, example=replace(row.example, tokens=tokens))


def measure(branch, encoded):
    stats = Counter()
    for x, y in batches(encoded):
        predictions, _ = network.forward(branch.params, x)
        active = x[:, :, 0] != 0
        modes = (predictions[0] * active[:, :, None]).sum(axis=0).argmax(axis=1)
        slots = predictions[1].argmax(axis=-1)
        gold = y[0][0]
        subject = [TAGS.index("B-subject"), TAGS.index("I-subject")]
        exact = ((slots == y[1]) | ~(np.isin(slots, subject) | np.isin(y[1], subject)) | ~active).all(axis=0)
        change = gold == MODES.index("change")
        stats["boundaries"] += int((change & exact).sum())
        ok = (modes == gold) & (((slots == y[1]) | ~active).all(axis=0) | (y[2] == -1))
        for head, labels in zip(predictions[2:], y[2:], strict=True):
            ok &= (labels == -1) | (head.argmax(axis=1) == labels)
        opening = (x[0] == branch.vocab["depth:0"]).any(axis=1)
        long_context = (x[0] == branch.vocab["depth:4"]).any(axis=1) & (gold == MODES.index("retain"))
        stats["opening"] += int((opening & ok).sum())
        stats["opening_total"] += int(opening.sum())
        stats["long_keep"] += int((long_context & ok).sum())
        stats["long_keep_total"] += int(long_context.sum())
        for i, key in enumerate(MODES):
            stats[key] += int((ok & (gold == i)).sum())
            stats[key + "_total"] += int((gold == i).sum())
    return dict(stats)


def fit(base, train, dev, seed, epochs):
    rng = np.random.default_rng(seed)
    rows = list(examples(train))
    texts = {normalized(r.example.text) for r in rows}
    validation = list(examples(dev))
    if not texts.isdisjoint(normalized(r.example.text) for r in validation):
        raise ValueError("overlapping validation examples")
    branch = transfer(base.reviser, rows, rng)
    report = dict(
        samples=len(rows),
        unique_texts=len(texts),
        dialogues=len(train),
        categories=Counter(r.mode for r in rows),
        trained=sum(v.size for v in branch.params.values()),
        validation_dialogues=len(dev),
        epochs=[],
    )
    encoded = encode(branch, rows)
    lex_rng = random.Random(seed)
    variants = [unseen_features(r, lex_rng) for r in rows if r.mode == "change"]
    batches_in = encoded + encode(branch, variants)
    batches_in.extend(e for r, e in zip(rows, encoded) if not r.history.last)
    report["weighted"] = len(batches_in)
    print(report, flush=True)
    valid = encode(branch, validation)
    best = None
    opt = network.Adam(branch.params, rate=0.0014)
    for epoch in range(1, epochs + 1):
        for x, y in batches(batches_in, rng):
            mask_subjects(x, y[1], branch.vocab, rng)
            mask_lexicon(x, branch.vocab, rng)
            opt.update(branch.params, network.gradients(branch.params, x, y, rng))
        score = measure(branch, valid)
        score["epoch"] = epoch
        print(score, flush=True)
        report["epochs"].append(score)
        rank = (
            sum(score[m] for m in MODES)
            + score["boundaries"]
            + score["change"]
            + score["retain"]
            + 3 * score["opening"]
            + score["long_keep"]
            - 2 * (score["pass_total"] - score["pass"])
        )
        if best is None or rank > best[0]:
            best = rank, epoch, {name: v.copy() for name, v in branch.params.items()}
    report["selected_epoch"] = best[1]
    model = base.with_components(subjects=Subjects(best[2], branch.vocab))
    return model, report


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--base", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--seed", type=int, default=2719)
    parser.add_argument("--chains", type=int, default=2800)
    parser.add_argument("--validation", type=int, default=160)
    parser.add_argument("--epochs", type=int, default=5)
    args = parser.parse_args()
    base = Model.load(args.base)
    if (
        not base.reviser
        or base.subjects
        or min(args.chains, args.validation, args.epochs) < 1
        or args.out.exists()
    ):
        parser.error("invalid subject training configuration")
    start = perf_counter()
    train, dev = build(args.seed, args.chains, args.validation)
    model, report = fit(base, train, dev, args.seed, args.epochs)
    report.update(
        stage="experimental",
        version=model.version,
        base=base.version,
        seed=args.seed,
        code_hash=digest(DATA.parent.rglob("*.py")),
        corpus_hash=corpus_digest(),
        seconds=round(perf_counter() - start, 2),
        peak_memory_bytes=peak_memory_bytes(),
    )
    args.out.mkdir(parents=True)
    model.save(args.out / "model.npz")
    (args.out / "report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(model.version)


if __name__ == "__main__":
    main()
