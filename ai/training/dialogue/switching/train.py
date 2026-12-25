import argparse
import hashlib
import json
import random
from collections import Counter
from pathlib import Path

import numpy as np

from ai.dialogue.switching import HEADS, MODES, Switching, initialize, vocabulary
from ai.model import network
from ai.runtime import Model
from ai.schema import QUESTIONS, TAGS
from ai.training.corpus import normalized
from ai.training.dialogue.switching.data import build, samples
from ai.training.dialogue.tracking.train import batches


def encode(model, rows, rng=None):
    data = []
    for row in rows:
        mask = set()
        if rng:
            for i, (token, label) in enumerate(zip(row.tokens, row.example.tags, strict=True)):
                if len(token.key) > 2 and rng.random() < (0.75 if label.endswith("-subject") else 0.13):
                    mask.add(i)
        topic = QUESTIONS.index(row.example.question) if row.sources.get("topic") == "set" else -1
        data.append(
            (
                model.inputs(row.tokens, row.history, mask),
                MODES.index(row.mode),
                [TAGS.index(t) for t in row.example.tags],
                [topic] + [HEADS[k].index(row.sources[k[6:]]) if row.sources else -1 for k in sorted(HEADS)],
            )
        )
    return data


def measure(model, encoded):
    stats = Counter()
    for x, y in batches(encoded, size=128):
        scores, _ = network.forward(model.params, x)
        active = x[:, :, 0] != 0
        modes = (scores[0] * active[:, :, None]).sum(axis=0).argmax(axis=1)
        gold = y[0][0]
        ok = (modes == gold) & (((scores[1].argmax(axis=2) == y[1]) | ~active).all(axis=0) | (y[-1] == -1))
        for head, labels in zip(scores[2:], y[2:], strict=True):
            ok &= (labels == -1) | (head.argmax(axis=1) == labels)
        stats["exact"] += int(ok.sum())
        for i, mode in enumerate(MODES):
            stats[mode] += int(((gold == i) & ok).sum())
            stats[mode + "_total"] += int((gold == i).sum())
    return dict(stats)


def train(train_chains, dev_chains, seed, epochs):
    rng = np.random.default_rng(seed)
    generator = random.Random(seed)
    rows = list(samples(train_chains, generator))
    valid = list(samples(dev_chains))
    texts = {normalized(r.example.text) for r in rows}
    if not texts.isdisjoint(normalized(r.example.text) for r in valid):
        raise ValueError("overlapping validation examples")
    digest = hashlib.sha256()
    for row in rows:
        digest.update(
            json.dumps(
                [
                    row.example.text,
                    row.example.tags,
                    row.example.question,
                    row.mode,
                    row.sources,
                    vars(row.history),
                ],
                sort_keys=True,
            ).encode()
        )
    vocab = vocabulary(rows)
    branch = Switching(initialize(len(vocab), rng), vocab)
    base_count = sum(len(c) - 1 for c in train_chains)
    report = dict(
        seed=seed,
        digest=digest.hexdigest(),
        dialogues=len(train_chains),
        examples=base_count,
        noisy=len(rows) - base_count,
        unique=len(texts),
        samples=len(rows),
        modes=Counter(r.mode for r in rows),
        trained=sum(a.size for a in branch.params.values()),
        validation=len(valid),
        epochs=[],
    )
    print(report, flush=True)
    opt = network.Adam(branch.params, rate=0.005)
    encoded = [encode(branch, rows, generator) for _ in range(2)]
    dev = encode(branch, valid)
    best = None
    for epoch in range(epochs):
        if epoch == epochs * 2 // 3:
            opt.rate *= 0.4
        for x, y in batches(encoded[epoch % 2], rng, size=128):
            opt.update(branch.params, network.gradients(branch.params, x, y, rng))
        score = measure(branch, dev)
        rank = score["exact"] - 3 * (score["pass_total"] - score["pass"]) + score["retain"] + score["change"]
        print(epoch + 1, score, flush=True)
        report["epochs"].append(score)
        if best is None or rank > best[0]:
            best = rank, epoch + 1, {k: v.copy() for k, v in branch.params.items()}
    report["selected_epoch"] = best[1]
    return Switching(best[2], vocab), report


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--base", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--seed", type=int, default=3027)
    parser.add_argument("--chains", type=int, default=2600)
    parser.add_argument("--validation", type=int, default=160)
    parser.add_argument("--epochs", type=int, default=6)
    args = parser.parse_args()
    base = Model.load(args.base)
    if (
        not base.opening
        or base.switching
        or min(args.chains, args.validation, args.epochs) <= 0
        or args.out.exists()
    ):
        parser.error("invalid switching training configuration")
    train_data, dev = build(args.seed, args.chains, args.validation)
    branch, report = train(train_data, dev, args.seed, args.epochs)
    model = base.with_components(switching=branch)
    report.update(version=model.version, base=base.version)
    args.out.mkdir(parents=True)
    model.save(args.out / "model.npz")
    (args.out / "report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(model.version)


if __name__ == "__main__":
    main()
