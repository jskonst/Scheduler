import argparse
import json
from collections import Counter
from pathlib import Path
from time import perf_counter

import numpy as np

from ai.dialogue import tracking, transition
from ai.model import network
from ai.runtime import Model
from ai.schema import QUESTIONS, TAGS
from ai.training.corpus import DATA, normalized
from ai.training.dialogue.tracking.train import batches, mask_lexicon
from ai.training.dialogue.transition.data import build
from ai.training.metadata import corpus_digest, digest, peak_memory_bytes


def transfer(ranker, rows, rng):
    vocab = tracking.terms(rows)
    params = transition.initialize(len(vocab), rng)
    for name, old in ranker.params.items():
        if name == "embedding":
            for key, i in vocab.items():
                if key in ranker.vocab:
                    params[name][i] = old[ranker.vocab[key]]
        elif name.startswith("action"):
            params[name][..., : old.shape[-1]] = old
        elif name in params:
            params[name][:] = old
    return transition.Transition(params, vocab)


def encode(model, rows):
    result = []
    for row in rows:
        selector = row.selector
        if selector == "back":
            selector = next(k for k in tracking.FIELDS if row.sources[k] == "back")
        query = row.mode in ("request", "switch", "refine") or selector in ("recent", "earliest")
        labels = [QUESTIONS.index(row.example.question) if query else -1]
        for head in sorted(transition.HEADS):
            target = selector if head == "track_selector" else row.sources[head[6:]]
            labels.append(transition.HEADS[head].index(target) if row.mode != "pass" else -1)
        result.append(
            (
                model.inputs(row.tokens, row.history),
                transition.MODES.index(row.mode),
                [TAGS.index(label) for label in row.example.tags],
                labels,
            )
        )
    return result


def measure(model, rows, mode_names=transition.MODES):
    counts = Counter()
    for inputs, targets in batches(rows):
        pred, _ = network.forward(model.params, inputs)
        mask = inputs[:, :, 0] != 0
        modes = (pred[0] * mask[:, :, None]).sum(axis=0).argmax(axis=-1)
        expected = targets[0][0]
        ok = modes == expected
        counts["mode"] += int(ok.sum())
        counts["false_accept"] += int(((expected == 0) & ~ok).sum())
        ok &= (expected == 0) | ((pred[1].argmax(axis=-1) == targets[1]) | ~mask).all(axis=0)
        for scores, labels in zip(pred[2:], targets[2:], strict=True):
            ok &= (labels < 0) | (scores.argmax(axis=1) == labels)
        counts["exact"] += int(ok.sum())
        for i, key in enumerate(mode_names):
            counts[key] += int((expected == i).sum())
            counts[key + "_exact"] += int(((expected == i) & ok).sum())
    return dict(counts, count=len(rows))


def fit(base, train, dev, seed, epochs):
    rng = np.random.default_rng(seed)
    branch = transfer(base.ranker, train, rng)
    rows, validation = encode(branch, train), encode(branch, dev)
    opt = network.Adam(branch.params, rate=0.0028)
    scores = []
    best = None
    for epoch in range(1, epochs + 1):
        for inputs, targets in batches(rows, rng):
            mask_lexicon(inputs, branch.vocab, rng)
            opt.update(branch.params, network.gradients(branch.params, inputs, targets, rng))
        score = measure(branch, validation)
        print(epoch, score, flush=True)
        scores.append(score)
        rank = score["exact"] + score["restore_exact"] + score["repair_exact"] - 3 * score["false_accept"]
        if not best or rank > best[0]:
            best = (
                rank,
                epoch,
                transition.Transition({k: v.copy() for k, v in branch.params.items()}, branch.vocab),
            )
    model = base.with_components(transitions=best[2])
    return model, dict(
        validation=scores, selected_epoch=best[1], trained=sum(a.size for a in branch.params.values())
    )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--base", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--chains", default=4000, type=int)
    parser.add_argument("--extra", default=58000, type=int)
    parser.add_argument("--distinctions", default=4200, type=int)
    parser.add_argument("--validation", default=2460, type=int)
    parser.add_argument("--epochs", default=6, type=int)
    parser.add_argument("--seed", default=2121, type=int)
    args = parser.parse_args()
    base = Model.load(args.base)
    if (
        not base.ranker
        or base.transitions
        or args.out.exists()
        or args.distinctions < 0
        or min(args.epochs, args.chains, args.extra, args.validation) < 1
    ):
        parser.error("expected a ranking checkpoint, positive counts and a new directory")
    start = perf_counter()
    train, dev, sizes = build(args.seed, args.chains, args.extra, args.validation, args.distinctions)
    print("training", len(train), sizes, "validation", len(dev), flush=True)
    model, report = fit(base, train, dev, args.seed, args.epochs)
    report.update(
        stage="experimental",
        version=model.version,
        base=base.version,
        seed=args.seed,
        chains=args.chains,
        samples=len(train),
        **sizes,
        unique_texts=len({normalized(t.example.text) for t in train}),
        modes=Counter(t.mode for t in train),
        operators=Counter(t.selector for t in train),
        code_hash=digest(DATA.parent.rglob("*.py")),
        corpus_hash=corpus_digest(),
        seconds=round(perf_counter() - start, 2),
        peak_memory_bytes=peak_memory_bytes()
    )
    args.out.mkdir(parents=True)
    model.save(args.out / "model.npz")
    (args.out / "report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(model.version)


if __name__ == "__main__":
    main()
