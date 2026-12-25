import argparse
import json
from collections import Counter
from pathlib import Path
from time import perf_counter

import numpy as np

from ai.dialogue import encode, memory, vocabulary
from ai.model import network
from ai.runtime import Model
from ai.schema import QUESTIONS, TAGS
from ai.training.corpus import DATA, normalized
from ai.training.dialogue.history import sequences
from ai.training.dialogue.history.rollout import collect, held_out
from ai.training.dialogue.history.train import batches, measure
from ai.training.metadata import corpus_digest, digest, peak_memory_bytes


def extend(branch, rows, rng):
    vocab = dict(branch.vocab)
    for term in vocabulary(rows):
        if term not in vocab:
            vocab[term] = len(vocab) + 1
    params = {name: v.copy() for name, v in branch.params.items()}
    added = len(vocab) - len(branch.vocab)
    if added:
        emb = params["embedding"]
        extra = rng.normal(0, 0.18, (added, emb.shape[1])).astype(np.float32)
        params["embedding"] = np.concatenate((emb, extra))
    return memory.Memory(params, vocab)


def samples(branch, rows):
    return [
        (
            encode(branch.vocab, t.tokens, t.history),
            branch.modes.index(t.mode),
            [TAGS.index(label) for label in t.example.tags],
            QUESTIONS.index(t.example.question) if t.example.question else -1,
            t.history,
            t.reference - 1,
        )
        for t in rows
    ]


def with_branch(base, branch):
    return base.with_components(recovery=branch)


def fit(base, seed, chains, rehearsal, epochs):
    rng = np.random.default_rng(seed)
    held = held_out()
    old, valid = sequences.build(42, rehearsal)
    dev = [t for chain in valid for t in chain]
    held.update(normalized(t.example.text) for t in dev)
    prompts, diagnostic = collect(base, 112, seed + 1, held, False)
    dev.extend(prompts)
    held.update(normalized(t.example.text) for t in prompts)
    rows = [t for chain in old for t in chain if normalized(t.example.text) not in held]
    report = dict(dev_rollout=diagnostic, rehearsal=len(rows), rounds=[], validation=[])
    best = None
    for stage, count in enumerate([chains, max(1, chains // 2)]):
        teacher = base if stage == 0 else with_branch(base, best[1])
        fresh, stats = collect(teacher, count, seed + stage + 2, held)
        stats.update(teacher=teacher.version, chains=count)
        print("rollout", stage, stats, flush=True)
        report["rounds"].append(stats)
        rows.extend(fresh)
        branch = extend(teacher.recovery or teacher.recall, rows, rng)
        training = samples(branch, rows)
        optimizer = network.Adam(branch.params, rate=0.002 if stage == 0 else 0.0012)
        for epoch in range(epochs):
            for batch, targets, keys in batches(training, rng):
                optimizer.update(branch.params, network.gradients(branch.params, batch, targets, rng, keys))
            score = measure(branch, dev)
            score.update(round=stage, epoch=epoch + 1)
            print("validation", score, flush=True)
            report["validation"].append(score)
            rank = (score["exact"] - 2 * score["false_continuations"], -score["false_continuations"])
            if best is None or rank > best[0]:
                best = (
                    rank,
                    memory.Memory({k: v.copy() for k, v in branch.params.items()}, branch.vocab),
                    score,
                )
    texts = {normalized(t.example.text) for t in rows}
    if texts & held:
        raise ValueError("training overlaps evaluation")
    model = with_branch(base, best[1])
    report.update(
        selected=best[2],
        version=model.version,
        train=len(rows),
        normalized_texts=len(texts),
        unique_texts=len({t.example.text for t in rows}),
        relations=Counter(t.mode for t in rows),
        trained=sum(v.size for v in model.recovery.params.values()),
    )
    return model, report


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--base", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--chains", default=2200, type=int)
    parser.add_argument("--rehearsal", default=1400, type=int)
    parser.add_argument("--epochs", default=2, type=int)
    parser.add_argument("--seed", default=57, type=int)
    args = parser.parse_args()
    base = Model.load(args.base)
    if not base.recall or base.recovery:
        parser.error("expected a memory model without a recovery branch")
    if min(args.chains, args.rehearsal, args.epochs) < 1 or args.out.exists():
        parser.error("specify positive counts and a new output directory")
    start = perf_counter()
    code_hash = digest(DATA.parent.rglob("*.py"))
    corpus_hash = corpus_digest()
    model, report = fit(base, args.seed, args.chains, args.rehearsal, args.epochs)
    report.update(
        stage="experimental",
        base=base.version,
        seed=args.seed,
        code_hash=code_hash,
        corpus_hash=corpus_hash,
        seconds=round(perf_counter() - start, 2),
        peak_memory_bytes=peak_memory_bytes(),
    )
    args.out.mkdir(parents=True)
    model.save(args.out / "model.npz")
    payload = json.dumps(report, indent=2)
    (args.out / "report.json").write_text(payload + "\n", encoding="utf-8")
    print(payload)


if __name__ == "__main__":
    main()
