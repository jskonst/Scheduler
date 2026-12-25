import argparse
import json
from collections import Counter
from pathlib import Path
from time import perf_counter

import numpy as np

from ai.dialogue import History, tracking
from ai.dialogue.replay import MODES, Replay, initialize
from ai.model import network
from ai.runtime import Model
from ai.schema import QUESTIONS, TAGS
from ai.training.corpus import DATA, normalized
from ai.training.dialogue.replay.data import build
from ai.training.dialogue.replay.engine import bridge, replay
from ai.training.dialogue.tracking.train import batches, mask_lexicon
from ai.training.metadata import corpus_digest, digest, peak_memory_bytes


def ideal(chains):
    for chain in chains:
        h = History()
        for turn in chain:
            yield turn.sample(h)
            if turn.mode not in ("pass", "ask"):
                state = turn.expected
                h = History(
                    last=state.topic,
                    previous=h.last,
                    topics=(state.topic, *h.topics[:14]),
                    group_active=bool(state.group),
                    subject_active=bool(state.subject),
                    other_day=state.date != 0,
                    selected=state.topic in ("first", "last"),
                )


def mine(chains, records):
    rows = []
    counts = Counter()
    for chain, transcript in zip(chains, records, strict=True):
        failed = False
        for turn, (h, match) in zip(chain, transcript, strict=True):
            if h is not None:
                copies = 1 + 2 * int(not match) + int(failed)
                rows.extend([turn.sample(h)] * copies)
                if not match:
                    counts[turn.mode] += 1
            failed = not match
    return rows, counts


def transfer(base, rows, rng):
    vocab = tracking.terms(rows)
    params = initialize(len(vocab), rng)
    for word, idx in vocab.items():
        prior = base.auditor.vocab.get(word)
        if prior:
            params["embedding"][idx] = base.auditor.params["embedding"][prior]
    for k in params:
        if k not in ("embedding", "action", "action.bias"):
            params[k][:] = base.auditor.params[k]
    return Replay(params, vocab)


def encode(model, rows):
    return [
        (
            model.inputs(r.tokens, r.history),
            MODES.index(r.mode),
            [TAGS.index(t) for t in r.example.tags],
            [QUESTIONS.index(r.example.question) if r.example.question else -1]
            + [tracking.SOURCES.index(r.sources[h[6:]]) if r.sources else -1 for h in sorted(tracking.HEADS)],
        )
        for r in rows
    ]


def mask_subjects(x, slots, vocab, rng):
    subjects = (slots == TAGS.index("B-subject")) | (slots == TAGS.index("I-subject"))
    hidden = subjects & (rng.random(slots.shape) < 0.35)
    if not hidden.any():
        return
    inputs = x[hidden]
    lexical_end = np.argmax(inputs >= vocab["last:"], axis=1)
    positions = np.arange(inputs.shape[1])
    erased = (positions > 0) & (positions < lexical_end[:, None])
    inputs[erased & (rng.random(inputs.shape) < 0.8)] = 0
    inputs[inputs == vocab["lex:subject"]] = vocab["lex:unknown"]
    x[hidden] = inputs


def snapshot(base, branch):
    trained = Replay({name: v.copy() for name, v in branch.params.items()}, branch.vocab)
    return base.with_components(reviser=trained)


def fit(base, proc, train, dev, n, seed, epochs, initial=None):
    rng = np.random.default_rng(seed)
    train_rows = list(ideal(train))
    texts = {normalized(r.example.text) for r in train_rows}
    if not texts.isdisjoint(normalized(t.example.text) for c in dev for t in c):
        raise ValueError("overlapping validation examples")
    branch = transfer(base, train_rows, rng)
    report = dict(
        samples=len(train_rows),
        unique_texts=len(texts),
        dialogues=len(train),
        replay_dialogues=n,
        categories=Counter(r.mode for r in train_rows),
        trained=sum(v.size for v in branch.params.values()),
        validation_dialogues=len(dev),
        rounds=[],
    )
    if initial is None:
        initial = replay(proc, base, train[:n]), replay(proc, base, dev)
    (records, stats), (dev_records, report["baseline"]) = initial
    print(report, stats, flush=True)
    best = None
    samples = encode(branch, train_rows)
    for stage, rate in enumerate((0.003, 0.0005), 1):
        extra, counts = mine(train[:n], records)
        rows = samples + encode(branch, extra)
        opt = network.Adam(branch.params, rate=rate)
        for epoch in range(epochs):
            for x, y in batches(rows, rng):
                if stage == 2:
                    mask_subjects(x, y[1], branch.vocab, rng)
                mask_lexicon(x, branch.vocab, rng)
                opt.update(branch.params, network.gradients(branch.params, x, y, rng))
            print("round", stage, "epoch", epoch + 1, flush=True)
            if stage == 1 and epoch + 1 < epochs:
                continue
            candidate = snapshot(base, branch)
            _, validation = replay(proc, candidate, dev, dev_records)
            result = dict(
                stage=stage,
                epoch=epoch + 1,
                input=stats,
                mined=counts,
                weighted_samples=len(extra),
                validation=validation,
                version=candidate.version,
            )
            report["rounds"].append(result)
            print(result, flush=True)
            rank = (
                validation["correct"]
                + 3 * validation["complete"]
                - 2 * validation["lost"]
                - validation["consecutive"]
                + 2 * validation["opening"]
            )
            if best is None or rank > best[0]:
                best = rank, stage, epoch + 1, candidate
        if stage == 1:
            records, stats = replay(proc, candidate, train[:n], records)
            print("second replay", stats, flush=True)
    report["selected_round"], report["selected_epoch"] = best[1:3]
    return best[3], report


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--base", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--bridge", type=Path)
    parser.add_argument("--seed", type=int, default=2619)
    parser.add_argument("--chains", type=int, default=3600)
    parser.add_argument("--replay", type=int, default=720)
    parser.add_argument("--validation", type=int, default=96)
    parser.add_argument("--epochs", type=int, default=4)
    args = parser.parse_args()
    base = Model.load(args.base)
    if (
        not base.auditor
        or base.reviser
        or not 1 <= args.replay <= args.chains
        or args.validation < 1
        or args.epochs < 1
        or args.out.exists()
    ):
        parser.error("invalid replay configuration")
    start = perf_counter()
    train, dev = build(args.seed, args.chains, args.validation)
    with bridge(args.bridge) as proc:
        model, report = fit(base, proc, train, dev, args.replay, args.seed, args.epochs)
    report.update(
        stage="experimental",
        version=model.version,
        base=base.version,
        seed=args.seed,
        epochs=args.epochs,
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
