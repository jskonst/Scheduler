import argparse
import json
from collections import Counter
from pathlib import Path
from time import perf_counter

import numpy as np

from ai.dialogue import tracking
from ai.dialogue.audit import Audit, initialize
from ai.dialogue.origin import timeline_params
from ai.model import network
from ai.runtime import Model
from ai.training.corpus import DATA, normalized
from ai.training.dialogue.audit.data import build, traces
from ai.training.dialogue.origin.train import paths, score_paths
from ai.training.dialogue.tracking.train import batches, encode, mask_lexicon, measure
from ai.training.metadata import corpus_digest, digest, peak_memory_bytes


def fit(base, size, validation, sequences, epochs, seed):
    train, dev = build(seed, size, validation)
    vocab = tracking.terms(train)
    rng = np.random.default_rng(seed)
    params = initialize(len(vocab), rng)
    for word, idx in vocab.items():
        old = base.tracker.vocab.get(word)
        if old:
            params["embedding"][idx] = base.tracker.params["embedding"][old]
    for k in params:
        if k != "embedding" and k in base.tracker.params:
            params[k][:] = base.tracker.params[k]
    branch = Audit(params, vocab)
    rows, checks = encode(branch, train), encode(branch, dev)
    states, test = traces(seed + 2, sequences), traces(seed + 3, validation, True)
    mem = timeline_params(params)
    opt, trace = network.Adam(params, rate=0.003), network.Adam(mem, rate=0.005)
    report = dict(
        samples=len(train),
        categories=Counter(r.mode for r in train),
        sequences=sequences,
        unique_texts=len({normalized(r.example.text) for r in train}),
        epochs=[],
        trained=sum(a.size for a in params.values()),
    )
    print(report, flush=True)
    best = None
    for epoch in range(1, epochs + 1):
        for x, y in paths(states, rng):
            trace.update(mem, network.gradients(mem, x, (y, np.zeros_like(y)), rng))
        for x, y in batches(rows, rng):
            mask_lexicon(x, vocab, rng)
            opt.update(params, network.gradients(params, x, y, rng))
        text = measure(params, checks)
        history = score_paths(mem, test)
        rank = text["exact"] + history["exact"] - 2 * (history["false_repair"] + text["false_accept"])
        report["epochs"].append(dict(text=text, history=history))
        print(epoch, text, history, flush=True)
        if best is None or rank > best[0]:
            best = rank, epoch, {name: p.copy() for name, p in params.items()}
    report["selected_epoch"] = best[1]
    model = base.with_components(auditor=Audit(best[2], vocab))
    return model, report


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--base", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--size", type=int, default=64000)
    parser.add_argument("--sequences", type=int, default=48000)
    parser.add_argument("--validation", type=int, default=3200)
    parser.add_argument("--seed", type=int, default=2519)
    parser.add_argument("--epochs", type=int, default=5)
    args = parser.parse_args()
    base = Model.load(args.base)
    if (
        not base.locator
        or base.auditor
        or args.out.exists()
        or min(args.size, args.sequences, args.validation, args.epochs) < 1
    ):
        parser.error("expected an origin checkpoint, positive counts and a new directory")
    start = perf_counter()
    model, report = fit(base, args.size, args.validation, args.sequences, args.epochs, args.seed)
    report.update(
        stage="experimental",
        version=model.version,
        base=base.version,
        seed=args.seed,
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
