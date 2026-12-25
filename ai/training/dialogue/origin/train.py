import argparse
import json
from collections import Counter
from pathlib import Path
from time import perf_counter

import numpy as np

from ai.dialogue import tracking
from ai.dialogue.origin import FIELDS, MODES, Origin, initialize, timeline_params
from ai.model import features, network
from ai.runtime import Model
from ai.schema import TAGS
from ai.training.corpus import DATA, normalized
from ai.training.dialogue.origin.data import build, timeline
from ai.training.dialogue.tracking.train import batches, mask_lexicon
from ai.training.metadata import corpus_digest, digest, peak_memory_bytes


def encode(branch, rows):
    return [
        (
            branch.inputs(r.tokens, r.history),
            MODES.index(r.mode),
            [TAGS.index(t) for t in r.example.tags],
            [-1, FIELDS.index(r.sources["field"]) if r.mode != "pass" else -1],
        )
        for r in rows
    ]


def assess(params, rows):
    counts = Counter()
    for x, targets in batches(rows):
        mask = x[:, :, 0] != 0
        (mode, slots, _, fields), _ = network.forward(params, x)
        actual = (mode * mask[:, :, None]).sum(axis=0).argmax(axis=1)
        matched = actual == targets[0][0]
        counts["mode"] += int(matched.sum())
        counts["false_alarm"] += int(((targets[3] < 0) & ~matched).sum())
        matched &= (targets[3] < 0) | (fields.argmax(axis=1) == targets[3])
        counts["field_mode"] += int(matched.sum())
        matched &= ((slots.argmax(axis=2) == targets[1]) | ~mask).all(axis=0)
        counts["exact"] += int(matched.sum())
    return dict(counts, count=len(rows))


def paths(rows, rng=None):
    if rng is not None:
        rng.shuffle(rows)
    for i in range(0, len(rows), 128):
        items = rows[i : i + 128]
        x = features.batch([seq for seq, _ in items])
        y = np.zeros(x.shape[:2], dtype=np.int32)
        for j, (_, labels) in enumerate(items):
            y[: len(labels), j] = labels
        yield x, y


def score_paths(params, rows):
    total = Counter()
    for x, y in paths(rows):
        scores = network.forward(params, x)[0][0]
        pred = scores.argmax(axis=2)
        pred[x[:, :, 0] == 0] = 0
        ok = (pred == y).all(axis=0)
        late = (y[2:] != 0).any(axis=0)
        total.update(
            exact=int(ok.sum()),
            delayed=int(late.sum()),
            delayed_exact=int((ok & late).sum()),
            false_repair=int((~ok & (y == 0).all(axis=0)).sum()),
        )
    return dict(total, count=len(rows))


def fit(base, size, validation, sequences, epochs, seed):
    train, dev = build(seed, size, validation)
    vocab = tracking.terms(train)
    rng = np.random.default_rng(seed)
    params = initialize(len(vocab), rng)
    for word, idx in vocab.items():
        old = base.reviewer.vocab.get(word)
        if old:
            params["embedding"][idx] = base.reviewer.params["embedding"][old]
    for k in params:
        if k.startswith(("left.", "right.")):
            params[k][:] = base.reviewer.params[k]
    branch = Origin(params, vocab)
    rows, checks = encode(branch, train), encode(branch, dev)
    states, test = timeline(seed + 2, sequences), timeline(seed + 3, validation, True)
    mem = timeline_params(params)
    opt, trace = network.Adam(params, rate=0.003), network.Adam(mem, rate=0.005)
    report = dict(
        samples=len(train),
        categories=Counter(r.mode for r in train),
        sequences=sequences,
        unique_texts=len({normalized(r.example.text) for r in train}),
        epochs=[],
        trained=sum(a.size for a in params.values()),
    )
    print(report, flush=True)
    best = None
    for epoch in range(1, epochs + 1):
        for x, y in paths(states, rng):
            trace.update(mem, network.gradients(mem, x, (y, np.zeros_like(y)), rng))
        for x, y in batches(rows, rng):
            mask_lexicon(x, vocab, rng)
            opt.update(params, network.gradients(params, x, y, rng))
        text = assess(params, checks)
        history = score_paths(mem, test)
        rank = text["exact"] + history["exact"] - 2 * (history["false_repair"] + text["false_alarm"])
        report["epochs"].append(dict(text=text, history=history))
        print(epoch, text, history, flush=True)
        if best is None or rank > best[0]:
            best = rank, epoch, {name: p.copy() for name, p in params.items()}
    report["selected_epoch"] = best[1]
    model = base.with_components(locator=Origin(best[2], vocab))
    return model, report


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--base", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--size", type=int, default=48000)
    parser.add_argument("--sequences", type=int, default=40000)
    parser.add_argument("--validation", type=int, default=2400)
    parser.add_argument("--seed", type=int, default=2417)
    parser.add_argument("--epochs", type=int, default=5)
    args = parser.parse_args()
    base = Model.load(args.base)
    if (
        not base.reviewer
        or base.locator
        or args.out.exists()
        or min(args.size, args.sequences, args.validation, args.epochs) < 1
    ):
        parser.error("expected a review checkpoint, positive counts and a new directory")
    start = perf_counter()
    model, report = fit(base, args.size, args.validation, args.sequences, args.epochs, args.seed)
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
