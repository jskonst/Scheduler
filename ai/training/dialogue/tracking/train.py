import argparse
import json
from collections import Counter
from pathlib import Path
from time import perf_counter

import numpy as np

from ai.dialogue import tracking
from ai.model import features, network
from ai.runtime import Model
from ai.schema import QUESTIONS, TAGS
from ai.training.corpus import DATA, normalized
from ai.training.dialogue.tracking.data import build
from ai.training.metadata import corpus_digest, digest, peak_memory_bytes


def encode(tracker, rows):
    return [
        (
            tracker.inputs(t.tokens, t.history),
            tracking.MODES.index(t.mode),
            [TAGS.index(label) for label in t.example.tags],
            [QUESTIONS.index(t.example.question) if t.example.question else -1]
            + [
                tracking.SOURCES.index(t.sources[name[6:]]) if t.mode != "pass" else -1
                for name in sorted(tracking.HEADS)
            ],
        )
        for t in rows
    ]


def mask_lexicon(inputs, vocab, rng):
    indices = [vocab["lex:" + label] for label in ("word", "subject")]
    hidden = rng.random(inputs.shape[:2]) < 0.24
    for index in indices:
        inputs[hidden[:, :, None] & (inputs == index)] = vocab["lex:unknown"]


def batches(rows, rng=None, size=96):
    if rng is not None:
        rng.shuffle(rows)
    rows.sort(key=lambda t: len(t[0]) // 4)
    for i in range(0, len(rows), size):
        xs, modes, tags, heads = zip(*rows[i : i + size])
        inputs = features.batch(xs)
        actions = np.broadcast_to(np.array(modes), inputs.shape[:2])
        slots = np.zeros(inputs.shape[:2], dtype=np.int32)
        for j, labels in enumerate(tags):
            slots[: len(labels), j] = labels
        yield inputs, (actions, slots, *np.array(heads).T)


def measure(params, rows):
    totals = Counter()
    for inputs, targets in batches(rows):
        mask = inputs[:, :, 0] != 0
        pred, _ = network.forward(params, inputs)
        mode = (pred[0] * mask[:, :, None]).sum(axis=0).argmax(axis=-1)
        ok = mode == targets[0][0]
        totals["mode"] += int(ok.sum())
        ignore = targets[2] == -1
        totals["false_accept"] += int((ignore & ~ok).sum())
        totals["read"] += int((~ignore).sum())
        ok &= ignore | ((pred[1].argmax(axis=-1) == targets[1]) | ~mask).all(axis=0)
        for j, key in enumerate(network.pooled_heads(params), start=2):
            correct = pred[j].argmax(axis=1) == targets[j]
            totals[key] += int((correct & ~ignore).sum())
            ok &= ignore | correct
        totals["exact"] += int(ok.sum())
    return dict(totals, count=len(rows))


def fit(base, train, dev, seed, epochs):
    rng = np.random.default_rng(seed)
    vocab = tracking.terms(train)
    branch = tracking.Tracker(tracking.initialize(len(vocab), rng), vocab)
    rows, validation = encode(branch, train), encode(branch, dev)
    opt = network.Adam(branch.params, rate=0.0035)
    scores = []
    best = None
    for epoch in range(1, epochs + 1):
        for inputs, targets in batches(rows, rng):
            mask_lexicon(inputs, vocab, rng)
            opt.update(branch.params, network.gradients(branch.params, inputs, targets, rng))
        score = measure(branch.params, validation)
        print(epoch, score, flush=True)
        scores.append(score)
        rank = score["exact"] - 3 * score["false_accept"], -score["false_accept"]
        if not best or rank > best[0]:
            best = rank, epoch, tracking.Tracker({k: v.copy() for k, v in branch.params.items()}, vocab)
    model = base.with_components(tracker=best[2])
    return model, dict(
        validation=scores, selected_epoch=best[1], trained=sum(a.size for a in branch.params.values())
    )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--base", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--chains", default=9600, type=int)
    parser.add_argument("--validation", default=180, type=int)
    parser.add_argument("--epochs", default=6, type=int)
    parser.add_argument("--seed", default=919, type=int)
    args = parser.parse_args()
    base = Model.load(args.base)
    if (
        not base.policy
        or base.tracker
        or args.out.exists()
        or min(args.epochs, args.chains, args.validation) < 1
    ):
        parser.error("expected a trajectory checkpoint, positive counts and a new directory")
    start = perf_counter()
    train, dev = build(args.seed, args.chains, args.validation)
    print("training turns", len(train), "validation", len(dev), flush=True)
    model, report = fit(base, train, dev, args.seed, args.epochs)
    report.update(
        stage="experimental",
        version=model.version,
        base=base.version,
        seed=args.seed,
        chains=args.chains,
        samples=len(train),
        unique_texts=len({normalized(t.example.text) for t in train}),
        sources={f: Counter(t.sources[f] for t in train if t.mode != "pass") for f in tracking.FIELDS},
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
