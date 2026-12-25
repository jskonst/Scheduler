import argparse
import json
from collections import Counter
from pathlib import Path
from time import perf_counter

import numpy as np

from ai.dialogue.confidence import LABELS, direct, encode, signals
from ai.runtime import Model
from ai.training.corpus import normalized
from ai.training.dialogue.confidence.samples import build
from ai.training.metadata import corpus_digest


def measure(base, s):
    turn = s.turn
    result, trace = base.interpret(turn.tokens, "free", turn.history)
    features = signals(result, turn.tokens, turn.history, trace)
    label = LABELS.index(s.label)
    trust = min(result["confidence"], result.get("question_confidence", 0.0))
    answered = direct(result)
    return features, (int(answered and s.correct(result)), label, int(answered), trust)


def collect(base, groups):
    observations = {}
    counts = Counter()
    for name, rows in groups.items():
        observations[name] = []
        for i, sample in enumerate(rows):
            features, target = measure(base, sample)
            observations[name].append((features, target))
            if name == "train":
                counts.update(features.keys())
            if i % 5000 == 0:
                print(name, i, flush=True)
    vocab = {k: i + 1 for i, k in enumerate(sorted(k for k, n in counts.items() if n >= 8))}
    arrays = {}
    for split, rows in observations.items():
        x = np.empty((len(rows), len(vocab)), np.float32)
        for i, (values, _) in enumerate(rows):
            x[i] = encode(vocab, values)
        arrays[split + "_x"] = x
        arrays[split + "_y"] = np.asarray([target for _, target in rows], np.float32)
    return vocab, arrays


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--base", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--size", type=int, default=32000)
    parser.add_argument("--holdout", type=int, default=2200)
    parser.add_argument("--seed", type=int, default=715)
    args = parser.parse_args()
    base = Model.load(args.base)
    if base.judge or not base.clarifier or args.out.exists() or min(args.size, args.holdout) < 1:
        parser.error("expected a clarifier checkpoint, new output path and positive counts")
    start = perf_counter()
    groups = build(args.seed, args.size, args.holdout)
    vocab, arrays = collect(base, groups)
    stats = {
        split: dict(
            count=len(rows),
            unique_texts=len({normalized(s.turn.example.text) for s in rows}),
            targets=Counter(s.label for s in rows),
        )
        for split, rows in groups.items()
    }
    report = dict(
        base=base.version,
        seed=args.seed,
        splits=stats,
        seconds=round(perf_counter() - start, 2),
        corpus_hash=corpus_digest(),
    )
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("xb") as f:
        np.savez_compressed(f, vocab=json.dumps(vocab), report=json.dumps(report), **arrays)
    print(report)


if __name__ == "__main__":
    main()
