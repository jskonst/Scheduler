import argparse
import hashlib
import json
from dataclasses import asdict
from pathlib import Path

import numpy as np

from ai.dialogue.planning import Planner
from ai.model.network import Adam
from ai.runtime import Model
from ai.training.corpus import normalized
from ai.training.dialogue.planning.data import batches, encode, splits


def digest(rows):
    checksum = hashlib.sha256()
    for example, history, target in rows:
        record = [example.text, asdict(history), asdict(target)]
        checksum.update(json.dumps(record, sort_keys=True).encode())
    return checksum.hexdigest()


def step(model, batch, optimizer=None):
    x, valid, labels = batch
    flat = x.reshape(-1, x.shape[-1]).astype(np.float32)
    hidden, logits = model.forward(flat)
    logits = logits.reshape(valid.shape)
    logits[~valid] = -np.inf
    correct = int(np.sum(np.argmax(logits, axis=1) == labels))
    if optimizer is not None:
        p = np.exp(logits - logits.max(axis=1, keepdims=True))
        p /= p.sum(axis=1, keepdims=True)
        p[np.arange(len(labels)), labels] -= 1
        dz = p.ravel() / len(labels)
        dh = (1 - hidden**2) * (dz[:, None] * model.params["score"])
        optimizer.update(model.params, dict(input=flat.T @ dh, bias=dh.sum(axis=0), score=hidden.T @ dz))
    return correct


def fit(train, dev, seed, epochs, architecture=Planner):
    rng = np.random.default_rng(seed)
    model = architecture(
        {k: rng.normal(0, 0.13, shape).astype(np.float32) for k, shape in architecture.shapes.items()}
    )
    optimizer = Adam(model.params, rate=0.008)
    examples, validation = list(batches(train)), list(batches(dev))
    best, scores = None, []
    for epoch in range(1, epochs + 1):
        rng.shuffle(examples)
        for batch in examples:
            step(model, batch, optimizer)
        score = sum(step(model, batch) for batch in validation)
        if not scores or score > max(scores):
            best = architecture({k: v.copy() for k, v in model.params.items()})
        scores.append(score)
        print(f"epoch {epoch}: {score}/{len(dev)}", flush=True)
    return best, scores


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--base", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--seed", type=int, default=310)
    parser.add_argument("--size", type=int, default=1100)
    parser.add_argument("--validation", type=int, default=140)
    parser.add_argument("--epochs", type=int, default=12)
    args = parser.parse_args()
    base = Model.load(args.base)
    if base.switching is None or min(args.size, args.validation, args.epochs) <= 0:
        parser.error("requires a switching model and positive training sizes")
    train, dev = splits(args.seed, args.size, args.validation)
    texts = {normalized(e.text) for e, _, _ in train}
    if any(normalized(e.text) in texts for e, _, _ in dev):
        raise ValueError("validation overlap")
    training, validation = encode(train), encode(dev)
    branch, scores = fit(training, validation, args.seed, args.epochs)
    model = base.with_components(planner=branch)
    report = dict(
        base=base.version,
        version=model.version,
        seed=args.seed,
        chains=args.size,
        train=len(train),
        unique=len(texts),
        alternatives=sum(len(x) for x, _ in training),
        validation=len(dev),
        train_digest=digest(train),
        dev_digest=digest(dev),
        validation_chains=args.validation,
        scores=scores,
        epoch=scores.index(max(scores)) + 1,
        parameters=sum(v.size for v in branch.params.values()),
    )
    args.out.mkdir(parents=True, exist_ok=True)
    model.save(args.out / "model.npz")
    with (args.out / "training.json").open("x", encoding="utf-8") as file:
        json.dump(report, file, indent=2)
    print(report)


if __name__ == "__main__":
    main()
