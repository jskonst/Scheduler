import argparse
import hashlib
import json
from collections import Counter
from pathlib import Path

from ai.dialogue.grounding import Grounder, matrix
from ai.model.catalog import WIDTH
from ai.runtime import Model
from ai.training.catalog.train import candidates
from ai.training.corpus import normalized
from ai.training.dialogue.grounding.data import dataset
from ai.training.dialogue.planning.train import fit


def encode(cases, bridge):
    rows, kinds = [], Counter()
    digest = hashlib.sha256()
    requests = [case.request() for case in cases]
    for case, batch in zip(cases, candidates(requests, bridge), strict=True):
        items = batch["Items"] or []
        names = [c["Name"] for c in items]
        if not names or case.target and case.target not in names:
            kinds["unreachable"] += 1
            continue
        target = names.index(case.target) if case.target else len(names)
        x = matrix([c["X"] for c in items], batch["Evidence"])
        rows.append((x, target))
        kinds[case.kind] += 1
        digest.update(json.dumps([case.request(), case.target, batch], sort_keys=True).encode())
    return rows, dict(
        total=len(cases),
        encoded=len(rows),
        kinds=kinds,
        digest=digest.hexdigest(),
        unique=len({normalized(c.text) for c in cases}),
        alternatives=sum(len(x) for x, _ in rows),
    )


def evaluate(branch, rows, strip=False):
    correct = 0
    for x, target in rows:
        if strip:
            x = x.copy()
            x[:, 2 * WIDTH : 2 * WIDTH + 3] = 0
            x[:, -2] = 0
        correct += int(branch.forward(x)[1].argmax() == target)
    return correct


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--base", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--bridge", type=Path)
    parser.add_argument("--seed", type=int, default=3201)
    parser.add_argument("--size", type=int, default=1800)
    parser.add_argument("--validation", type=int, default=240)
    parser.add_argument("--epochs", type=int, default=16)
    args = parser.parse_args()
    base = Model.load(args.base)
    if base.planner is None or base.catalog is None or min(args.size, args.validation, args.epochs) <= 0:
        parser.error("requires a planner, a catalog ranker and positive sizes")
    dev = dataset(args.seed + 1, args.validation, True)
    train = dataset(args.seed, args.size, exclude={normalized(c.text) for c in dev})
    training, train_stats = encode(train, args.bridge)
    validation, dev_stats = encode(dev, args.bridge)
    branch, scores = fit(training, validation, args.seed, args.epochs, Grounder)
    model = base.with_components(grounder=branch)
    report = dict(
        base=base.version,
        version=model.version,
        seed=args.seed,
        train=train_stats,
        validation=dev_stats,
        scores=scores,
        epoch=scores.index(max(scores)) + 1,
        parameters=sum(v.size for v in branch.params.values()),
        correct=evaluate(branch, validation),
        without_schedule=evaluate(branch, validation, True),
    )
    args.out.mkdir(parents=True, exist_ok=True)
    model.save(args.out / "model.npz")
    with (args.out / "training.json").open("x", encoding="utf-8") as file:
        json.dump(report, file, indent=2)
    print(report)


if __name__ == "__main__":
    main()
