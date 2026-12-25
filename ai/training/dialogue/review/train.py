import argparse
import json
import random
from collections import Counter
from pathlib import Path
from time import perf_counter

import numpy as np

from ai.dialogue import selective, tracking
from ai.dialogue.review import (
    HEADS,
    KEYS,
    MODES,
    OPS,
    VERDICTS,
    Plan,
    Review,
    available,
    classify,
    compare_features,
    initialize,
    proposal,
)
from ai.model import features, network
from ai.runtime import Model
from ai.training.corpus import DATA, normalized
from ai.training.dialogue.review.data import build
from ai.training.dialogue.tracking.train import batches, mask_lexicon
from ai.training.dialogue.transition.train import measure
from ai.training.metadata import corpus_digest, digest, peak_memory_bytes


def transfer(previous, rows, rng):
    vocab = tracking.terms(rows)
    params = initialize(len(vocab), rng)
    for name, value in params.items():
        key = name.split(".")[0]
        if name == "embedding":
            for word, idx in vocab.items():
                if word in previous.vocab:
                    value[idx] = previous.params[name][previous.vocab[word]]
        elif key in HEADS:
            value[:] = previous.params[name][..., [selective.HEADS[key].index(op) for op in OPS]]
        elif key not in ("action", "compare", "verdict"):
            value[:] = previous.params[name]
    return Review(params, vocab)


def encode(model, rows):
    result = []
    for row in rows:
        labels = [-1] + [OPS.index(row.sources[k[6:]]) if row.mode == "edit" else -1 for k in sorted(HEADS)]
        result.append(
            (model.inputs(row.tokens, row.history), MODES.index(row.mode), [0] * len(row.tokens), labels)
        )
    return result


def variants(row, rng):
    if row.mode != "edit":
        yield Plan("pass")
        yield Plan("edit", ("back", "keep", "keep", "keep"))
        yield Plan(rng.choice(("previous", "start")))
        return
    ops = tuple(row.sources[k] for k in KEYS)
    yield Plan("edit", ops)
    yield Plan("pass")
    changed = [i for i, op in enumerate(ops) if op != "keep"]
    kept = [i for i, op in enumerate(ops) if op == "keep"]
    for i in (rng.choice(changed), rng.choice(kept)):
        alt = list(ops)
        alt[i] = rng.choice([op for op in OPS if op != ops[i]])
        yield Plan("edit", tuple(alt))


def target(gold, candidate, h):
    if gold.mode == "pass":
        return "pass"
    if gold.mode == "ask" or not available(gold, h):
        return "clarify"
    return "accept" if gold == candidate else "revise"


def comparisons(base, branch, rows, seed, actual):
    rng = random.Random(seed)
    inputs, labels, live = [], [], []
    for i in range(0, len(rows), 96):
        batch = rows[i : i + 96]
        xs = features.batch([branch.inputs(r.tokens, r.history) for r in batch])
        predictions, _ = network.forward(branch.params, xs)
        fields = {k[6:]: p for k, p in zip(sorted(HEADS), predictions[3:], strict=True)}
        for j, row in enumerate(batch):
            probs = predictions[0][: len(row.tokens), j].mean(axis=0)
            sources = [fields[k][j] for k in KEYS]
            gold = Plan(row.mode, tuple(row.sources[k] for k in KEYS) if row.mode == "edit" else ())
            options = list(variants(row, rng))
            if i + j < actual:
                original = base.parse(row.example.text, history=row.history)
                options.append(proposal(original, row.history))
            for n, candidate in enumerate(options):
                _, _, x = compare_features(probs, sources, candidate, row.history)
                inputs.append(x)
                labels.append(VERDICTS.index(target(gold, candidate, row.history)))
                live.append(i + j < actual and n == len(options) - 1)
    return np.stack(inputs), np.array(labels), np.array(live)


def train_verdict(params, rows, rng, epochs=18):
    x, y, _ = rows
    opt = network.Adam(params, rate=0.006)
    for _ in range(epochs):
        order = rng.permutation(len(y))
        for start in range(0, len(order), 128):
            idx = order[start : start + 128]
            delta, h = classify(params, x[idx])
            delta[np.arange(len(idx)), y[idx]] -= 1
            delta /= len(idx)
            dh = (delta @ params["verdict"].T) * (1 - h * h)
            opt.update(
                params,
                {
                    "verdict": h.T @ delta,
                    "verdict.bias": delta.sum(axis=0),
                    "compare": x[idx].T @ dh,
                    "compare.bias": dh.sum(axis=0),
                },
            )


def metrics(params, data):
    x, y, live = data
    predicted = classify(params, x)[0].argmax(axis=1)
    return {
        key: dict(
            total=int(sub.sum()),
            correct=int(((predicted == y) & sub).sum()),
            unsafe_accept=int(((predicted == 1) & (y != 1) & sub).sum()),
            matrix=np.bincount(y[sub] * 4 + predicted[sub], minlength=16).reshape(4, 4).tolist(),
        )
        for key, sub in (("all", np.ones_like(live)), ("model", live))
    }


def fit(base, train, calibration, dev, seed, epochs):
    rng = np.random.default_rng(seed)
    branch = transfer(base.selection, train, rng)
    rows, validation = encode(branch, train), encode(branch, dev)
    opt = network.Adam(branch.params, rate=0.003)
    scores = []
    best = None
    for epoch in range(1, epochs + 1):
        for inputs, targets in batches(rows, rng):
            mask_lexicon(inputs, branch.vocab, rng)
            opt.update(branch.params, network.gradients(branch.params, inputs, targets, rng))
        score = measure(branch, validation, MODES)
        scores.append(score)
        print(epoch, score, flush=True)
        rank = score["exact"] + score["edit_exact"] - 2 * score["false_accept"]
        if not best or rank > best[0]:
            best = rank, epoch, {k: v.copy() for k, v in branch.params.items()}
    branch = Review(best[2], branch.vocab)
    examples = comparisons(base, branch, calibration, seed + 3, len(calibration))
    train_verdict(branch.params, examples, rng)
    checks = comparisons(base, branch, dev, seed + 4, len(dev))
    model = base.with_components(reviewer=branch)
    return model, dict(
        validation=scores,
        selected_epoch=best[1],
        trained=sum(a.size for a in branch.params.values()),
        comparisons=len(examples[1]),
        proposals=int(examples[2].sum()),
        model_labels=Counter(VERDICTS[v] for v in examples[1][examples[2]]),
        verdicts=metrics(branch.params, checks),
    )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--base", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--size", default=61600, type=int)
    parser.add_argument("--calibration", default=4000, type=int)
    parser.add_argument("--validation", default=2000, type=int)
    parser.add_argument("--epochs", default=5, type=int)
    parser.add_argument("--seed", default=2340, type=int)
    args = parser.parse_args()
    base = Model.load(args.base)
    if (
        not base.selection
        or base.reviewer
        or args.out.exists()
        or min(args.epochs, args.size, args.calibration, args.validation) < 1
    ):
        parser.error("expected a selective checkpoint, positive counts and a new directory")
    start = perf_counter()
    train, calibration, dev, stats = build(args.seed, args.size, args.calibration, args.validation)
    print("training", len(train), stats, "comparisons", len(calibration), "dev", len(dev), flush=True)
    model, report = fit(base, train, calibration, dev, args.seed, args.epochs)
    report.update(
        stage="experimental",
        version=model.version,
        base=base.version,
        seed=args.seed,
        samples=len(train),
        categories=stats,
        unique_texts=len({normalized(t.example.text) for t in train + calibration}),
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
