import argparse
import json
import os
import platform
import sys
from pathlib import Path
from time import perf_counter

import numpy as np

from ai.model import features, network, sequence
from ai.runtime import Model
from ai.schema import INTENTS, QUESTIONS, TAGS, decode
from ai.training.baseline import compare
from ai.training.corpus import DATA, dataset, training_lines
from ai.training.metadata import corpus_digest, digest, peak_memory_bytes


def encode_training(vocab, examples):
    inputs = []
    for item in examples:
        inputs.append(
            (
                features.encode(vocab, item.context, item.tokens),
                [INTENTS.index(x) for x in item.intents],
                [TAGS.index(x) for x in item.tags],
                QUESTIONS.index(item.question) if item.question else -1,
            )
        )
    return inputs


def minibatches(encoded, rng, size=48):
    inputs = encoded.copy()
    rng.shuffle(inputs)
    inputs.sort(key=lambda row: len(row[0]) // 4)
    for start in range(0, len(inputs), size):
        rows, intents, tags, questions = zip(*inputs[start : start + size])
        indices = features.batch(rows)
        targets = []
        for items in (intents, tags):
            values = np.zeros(indices.shape[:2], dtype=np.int32)
            for i, labels in enumerate(items):
                values[: len(labels), i] = labels
            targets.append(values)
        targets.append(np.array(questions, dtype=np.int32))
        yield indices, targets


def clause_targets(inputs, intents):
    mask = inputs[:, :, 0] != 0
    mixed = ((intents != intents[0]) & mask).any(axis=0)
    return np.where(mixed, len(INTENTS), intents[0])


def evaluate(model, examples):
    matches, intents, elapsed = 0, 0, []
    questions, answered = 0, 0
    by_intent = {}
    squared_errors = []
    confident, confident_exact = 0, 0
    for item in examples:
        start = perf_counter()
        result = model.parse(item.text, item.context)
        actual = result["actions"]
        elapsed.append((perf_counter() - start) * 1000)
        expected = decode(item.tokens, item.intents, item.tags)
        key = "+".join(a["intent"] for a in expected)
        group = by_intent.setdefault(key, {"count": 0, "exact": 0})
        group["count"] += 1
        group["exact"] += actual == expected
        intents += [a["intent"] for a in actual] == [a["intent"] for a in expected]
        matches += actual == expected
        if item.question:
            questions += 1
            answered += result.get("question") == item.question and actual == expected
        squared_errors.append((result["confidence"] - float(actual == expected)) ** 2)
        if result["confidence"] >= 0.7:
            confident += 1
            confident_exact += actual == expected
    return {
        "count": len(examples),
        "intents": intents,
        "exact": matches,
        "questions": questions,
        "answered": answered,
        "confidence_threshold": 0.7,
        "accepted": confident,
        "accepted_exact": confident_exact,
        "brier": round(sum(squared_errors) / len(examples), 6),
        "p95_ms": round(float(np.percentile(elapsed, 95)), 2),
        "by_intent": by_intent,
    }


def fit(train, dev, seed, epochs):
    rng = np.random.default_rng(seed)
    vocab = features.vocabulary(train)
    params = network.initialize(
        len(vocab), rng, questions=True, extra_heads={"track_clause": (*INTENTS, "combined")}
    )
    optimizer = network.Adam(params)
    encoded = encode_training(vocab, train)
    best = None
    for epoch in range(1, epochs + 1):
        for inputs, targets in minibatches(encoded, rng):
            targets.append(clause_targets(inputs, targets[0]))
            optimizer.update(params, network.gradients(params, inputs, targets, rng))
        score = evaluate(Model(params, vocab), dev)
        print(
            f"epoch {epoch:2}  intents {score['intents']}/{len(dev)}  exact {score['exact']}/{len(dev)}",
            flush=True,
        )
        rank = (score["exact"], score["intents"], score["answered"], -score["brier"])
        if best is None or rank > best[0]:
            best = (rank, epoch, Model({k: v.copy() for k, v in params.items()}, vocab))
    selected = best[2]
    return best[1], Model({**selected.params, **sequence.estimate(train)}, vocab)


def reviewed_examples():
    if os.environ.get("SCHEDULER_AI_REVIEWED") == "stdin":
        return json.load(sys.stdin)
    return ()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--epochs", type=int, default=18)
    parser.add_argument("--variants", type=int, default=12)
    args = parser.parse_args()
    if args.epochs < 1 or args.variants < 1 or args.out.exists():
        parser.error("positive epochs and variants and a new output directory are required")
    start = perf_counter()
    train, dev = dataset(args.seed, args.variants, reviewed=reviewed_examples())
    epoch, model = fit(train, dev, args.seed, args.epochs)
    elapsed = perf_counter() - start
    peak = peak_memory_bytes()
    report = {
        "version": model.version,
        "stage": "experimental",
        "seed": args.seed,
        "epochs": args.epochs,
        "selected_epoch": epoch,
        "variants": args.variants,
        "python": platform.python_version(),
        "numpy": np.__version__,
        "code_hash": digest(DATA.parent.rglob("*.py")),
        "corpus_hash": corpus_digest(),
        "parameters": sum(v.size for v in model.params.values()),
        "templates": len(training_lines()),
        "train": len(train),
        "validation": evaluate(model, dev),
        "trigram_intents": compare(train, dev),
        "seconds": round(elapsed, 2),
        "peak_memory_bytes": peak,
    }
    args.out.mkdir(parents=True)
    model.save(args.out / "model.npz")
    payload = json.dumps(report, indent=2)
    (args.out / "report.json").write_text(payload + "\n", encoding="utf-8")
    print(payload)


if __name__ == "__main__":
    main()
