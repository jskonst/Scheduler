import argparse
import json
from collections import Counter
from pathlib import Path
from time import perf_counter

import numpy as np

from ai.dialogue import ranking, tracking
from ai.model import network
from ai.runtime import Model
from ai.schema import QUESTIONS, TAGS
from ai.training.corpus import DATA, normalized
from ai.training.dialogue.ranking.data import build, contrast
from ai.training.dialogue.tracking.train import batches as tracking_batches
from ai.training.dialogue.tracking.train import mask_lexicon
from ai.training.metadata import corpus_digest, digest, peak_memory_bytes


def transfer(tracker, rows, rng):
    vocab = tracking.terms(rows)
    params = ranking.initialize(len(vocab), rng)
    for name, old in tracker.params.items():
        if name == "embedding":
            for key, i in vocab.items():
                if key in tracker.vocab:
                    params[name][i] = old[tracker.vocab[key]]
        elif name.startswith("action"):
            params[name][..., : len(tracking.MODES)] = old
        else:
            params[name][:] = old
    return ranking.Ranker(params, vocab)


def encode(model, rows):
    result = []
    for row in rows:
        supervised = row.mode != "pass"
        topic = QUESTIONS.index(row.example.question) if row.mode == "request" else -1
        sources = [
            tracking.SOURCES.index(row.sources[h[6:]]) if supervised else -1 for h in sorted(tracking.HEADS)
        ]
        targets = [topic, *sources, row.index if supervised else -1]
        example = (
            model.inputs(row.tokens, row.history),
            ranking.MODES.index(row.mode),
            [TAGS.index(label) for label in row.example.tags],
            targets,
        )
        result.append((example, ranking.keys(row.history)))
    return result


def batches(rows, rng=None, size=96):
    if rng is not None:
        rng.shuffle(rows)
    rows.sort(key=lambda t: len(t[0][0]) // 4)
    for i in range(0, len(rows), size):
        examples, keys = zip(*rows[i : i + size])
        inputs, targets = next(tracking_batches(list(examples), size=size))
        yield inputs, targets, np.stack(keys)


def measure(model, rows):
    totals = Counter()
    restore = ranking.MODES.index("restore")
    for inputs, targets, keys in batches(rows):
        pred, _ = network.forward(model.params, inputs, keys=keys)
        mask = inputs[:, :, 0] != 0
        mode = (pred[0] * mask[:, :, None]).sum(axis=0).argmax(axis=-1)
        ok = mode == targets[0][0]
        skip = targets[-1] < 0
        totals["false_accept"] += int((skip & ~ok).sum())
        ok &= skip | ((pred[1].argmax(axis=-1) == targets[1]) | ~mask).all(axis=0)
        for scores, labels in zip(pred[2:], targets[2:], strict=True):
            ok &= (labels < 0) | (scores.argmax(axis=1) == labels)
        for name, selected in (
            ("restore", targets[0][0] == restore),
            ("distant", targets[-1] >= 3),
            ("competition", targets[-1] > 0),
            ("all", np.ones_like(ok)),
        ):
            totals[name] += int(selected.sum())
            totals[name + "_exact"] += int((ok & selected).sum())
            totals[name + "_index"] += int((selected & (pred[-1].argmax(axis=1) == targets[-1])).sum())
    return dict(totals)


def fit(base, train, dev, seed, epochs):
    rng = np.random.default_rng(seed)
    branch = transfer(base.tracker, train, rng)
    rows, validation = encode(branch, train), encode(branch, dev)
    opt = network.Adam(branch.params, rate=0.003)
    scores = []
    best = None
    for epoch in range(1, epochs + 1):
        for inputs, targets, keys in batches(rows, rng):
            mask_lexicon(inputs, branch.vocab, rng)
            opt.update(branch.params, network.gradients(branch.params, inputs, targets, rng, keys))
        score = measure(branch, validation)
        print(epoch, score, flush=True)
        scores.append(score)
        rank = score["all_exact"] + score["competition_exact"] - 3 * score["false_accept"]
        if not best or rank > best[0]:
            best = rank, epoch, ranking.Ranker({k: v.copy() for k, v in branch.params.items()}, branch.vocab)
    model = base.with_components(ranker=best[2])
    return model, dict(
        validation=scores, selected_epoch=best[1], trained=sum(a.size for a in branch.params.values())
    )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--base", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--chains", default=8000, type=int)
    parser.add_argument("--validation", default=240, type=int)
    parser.add_argument("--epochs", default=5, type=int)
    parser.add_argument("--seed", default=2020, type=int)
    args = parser.parse_args()
    base = Model.load(args.base)
    if (
        not base.tracker
        or base.ranker
        or args.out.exists()
        or min(args.epochs, args.chains, args.validation) < 1
    ):
        parser.error("expected a tracking checkpoint, positive counts and a new directory")
    start = perf_counter()
    train, dev = build(args.seed, args.chains, args.validation)
    paired = contrast(train, args.seed + 2)
    turns = len(train)
    train.extend(paired)
    print("training turns", turns, "paired", len(paired), "validation", len(dev), flush=True)
    model, report = fit(base, train, dev, args.seed, args.epochs)
    report.update(
        stage="experimental",
        version=model.version,
        base=base.version,
        seed=args.seed,
        chains=args.chains,
        samples=len(train),
        turns=turns,
        paired=len(paired),
        unique_texts=len({normalized(t.example.text) for t in train}),
        positions=Counter(t.index for t in train if t.mode != "pass"),
        modes=Counter(t.mode for t in train),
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
