import argparse
import json
from pathlib import Path
from time import perf_counter

import numpy as np

from ai.dialogue import selective, tracking
from ai.model import network
from ai.runtime import Model
from ai.schema import QUESTIONS, TAGS
from ai.training.corpus import DATA, normalized
from ai.training.dialogue.selective.data import build
from ai.training.dialogue.tracking.train import batches, mask_lexicon
from ai.training.dialogue.transition.train import measure
from ai.training.metadata import corpus_digest, digest, peak_memory_bytes


def transfer(previous, rows, rng):
    vocab = tracking.terms(rows)
    params = selective.initialize(len(vocab), rng)
    for name, value in params.items():
        if name == "embedding":
            for word, idx in vocab.items():
                if word in previous.vocab:
                    value[idx] = previous.params[name][previous.vocab[word]]
        elif name.startswith(("action", "track_topic")):
            continue
        elif name.startswith("track_"):
            value[..., : len(tracking.SOURCES)] = previous.params[name]
        else:
            value[:] = previous.params[name]
    return selective.Selective(params, vocab)


def encode(branch, rows):
    result = []
    for row in rows:
        labels = [QUESTIONS.index(row.example.question) if row.sources["topic"] == "set" else -1]
        for head in sorted(selective.HEADS):
            labels.append(selective.HEADS[head].index(row.sources[head[6:]]) if row.mode == "edit" else -1)
        result.append(
            (
                branch.inputs(row.tokens, row.history),
                selective.MODES.index(row.mode),
                [TAGS.index(label) for label in row.example.tags],
                labels,
            )
        )
    return result


def fit(base, train, dev, seed, epochs):
    rng = np.random.default_rng(seed)
    branch = transfer(base.transitions, train, rng)
    rows, validation = encode(branch, train), encode(branch, dev)
    opt = network.Adam(branch.params, rate=0.003)
    scores = []
    best = None
    for epoch in range(1, epochs + 1):
        for inputs, targets in batches(rows, rng):
            mask_lexicon(inputs, branch.vocab, rng)
            opt.update(branch.params, network.gradients(branch.params, inputs, targets, rng))
        score = measure(branch, validation, selective.MODES)
        print(epoch, score, flush=True)
        scores.append(score)
        rank = score["exact"] + score["edit_exact"] - 3 * score["false_accept"]
        if not best or rank > best[0]:
            best = (
                rank,
                epoch,
                selective.Selective({k: v.copy() for k, v in branch.params.items()}, branch.vocab),
            )
    model = base.with_components(selection=best[2])
    return model, dict(
        validation=scores, selected_epoch=best[1], trained=sum(a.size for a in branch.params.values())
    )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--base", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--chains", default=9000, type=int)
    parser.add_argument("--validation", default=320, type=int)
    parser.add_argument("--epochs", default=6, type=int)
    parser.add_argument("--seed", default=2212, type=int)
    args = parser.parse_args()
    base = Model.load(args.base)
    if (
        not base.transitions
        or base.selection
        or args.out.exists()
        or min(args.epochs, args.chains, args.validation) < 1
    ):
        parser.error("expected a transition checkpoint, positive counts and a new directory")
    start = perf_counter()
    train, dev, stats = build(args.seed, args.chains, args.validation)
    print("training", len(train), stats, "validation", len(dev), flush=True)
    model, report = fit(base, train, dev, args.seed, args.epochs)
    report.update(
        stage="experimental",
        version=model.version,
        base=base.version,
        seed=args.seed,
        chains=args.chains,
        samples=len(train),
        categories=stats,
        unique_texts=len({normalized(t.example.text) for t in train}),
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
