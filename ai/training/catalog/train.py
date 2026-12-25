import argparse
import hashlib
import json
import subprocess
from collections import Counter
from pathlib import Path

import numpy as np

from ai.model.catalog import SHAPES, Ranker
from ai.model.network import Adam
from ai.runtime import Model
from ai.training.catalog.data import cases


def candidates(samples, bridge=None):
    cmd = [str(bridge)] if bridge else ["go", "run", "-buildvcs=false", "./cmd/ai-catalog"]
    with subprocess.Popen(
        cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, encoding="utf-8"
    ) as p:
        for i in range(0, len(samples), 128):
            batch = samples[i : i + 128]
            p.stdin.write(json.dumps(batch, ensure_ascii=False) + "\n")
            p.stdin.flush()
            result = json.loads(p.stdout.readline())
            if len(result) != len(batch):
                raise ValueError("invalid catalog batch")
            yield from result
        p.stdin.close()
        if p.wait():
            raise RuntimeError("catalog bridge failed")


def dataset(seed, validation, bridge):
    data = list(cases(seed, validation))
    rows, labels = [], []
    found = missed = 0
    digest = hashlib.sha256()
    for case, items in zip(data, candidates([c[0] for c in data], bridge), strict=True):
        sample, target, partial, kind = case
        digest.update(json.dumps([case, items], ensure_ascii=False).encode())
        if target:
            if any(c["Name"] == target for c in items or []):
                found += 1
            else:
                missed += 1
        for c in items or []:
            rows.append(c["X"])
            labels.append(2 if c["Name"] == target else 1 if c["Name"] in partial else 0)
    return (
        np.asarray(rows, dtype=np.float32),
        np.asarray(labels),
        dict(
            queries=len(data),
            categories=Counter(c[3] for c in data),
            pairs=len(rows),
            labels=np.bincount(labels).tolist(),
            retrieved=found,
            missed=missed,
            digest=digest.hexdigest(),
        ),
    )


def train(x, y, seed, epochs):
    rng = np.random.default_rng(seed)
    params = {k: rng.normal(0, 0.22, shape).astype(np.float32) for k, shape in SHAPES.items()}
    ranker, opt = Ranker(params), Adam(params)
    weights = (len(y) / (3 * np.bincount(y))) ** 0.5
    for _ in range(epochs):
        order = rng.permutation(len(y))
        for i in range(0, len(y), 128):
            ids = order[i : i + 128]
            a, b = x[ids], y[ids]
            h, delta = ranker.forward(a)
            delta[np.arange(len(ids)), b] -= 1
            delta *= weights[b, None] / len(ids)
            dh = (delta @ params["output"].T) * (1 - h * h)
            opt.update(
                params,
                {
                    "output": h.T @ delta,
                    "bias": delta.sum(axis=0),
                    "input": a.T @ dh,
                    "hidden": dh.sum(axis=0),
                },
            )
    return ranker


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--base", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--bridge", type=Path)
    parser.add_argument("--seed", type=int, default=28017)
    parser.add_argument("--epochs", type=int, default=28)
    args = parser.parse_args()
    base = Model.load(args.base)
    x, y, stats = dataset(args.seed, False, args.bridge)
    valid, labels, check = dataset(args.seed + 1, True, args.bridge)
    ranker = train(x, y, args.seed, args.epochs)
    scores = ranker.scores(valid)
    check["correct"] = int((scores.argmax(axis=1) == labels).sum())
    check["false_accepts"] = int(((scores[:, 2] >= 0.85) & (labels != 2)).sum())
    version = base.version
    model = base.with_components(catalog=ranker)
    args.out.mkdir(parents=True, exist_ok=True)
    model.save(args.out / "model.npz")
    report = dict(
        base=version, version=model.version, train=stats, validation=check, seed=args.seed, epochs=args.epochs
    )
    (args.out / "catalog.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report))


if __name__ == "__main__":
    main()
