import argparse
import json
import random
from collections import Counter
from pathlib import Path
from time import perf_counter

import numpy as np

from ai.dialogue import trajectory, vocabulary
from ai.model import network
from ai.runtime import Model
from ai.schema import QUESTIONS, TAGS
from ai.training.corpus import DATA, normalized
from ai.training.dialogue.focus.train import generate
from ai.training.dialogue.history import episodes
from ai.training.dialogue.history.rollout import held_out
from ai.training.dialogue.history.sequences import Generator
from ai.training.dialogue.history.train import batches
from ai.training.metadata import corpus_digest, digest, peak_memory_bytes


def extend(branch, rows, rng):
    vocab = dict(branch.vocab)
    trajectory.extend_vocabulary(vocab)
    for term in vocabulary(rows):
        if term not in vocab:
            vocab[term] = len(vocab) + 1
    params = {name: v.copy() for name, v in branch.params.items()}
    emb = params["embedding"]
    extra = rng.normal(0, 0.08, (len(vocab) - len(branch.vocab), emb.shape[1])).astype(np.float32)
    params["embedding"] = np.concatenate((emb, extra))
    return trajectory.Trajectory(params, vocab)


def snapshot(base, branch):
    policy = trajectory.Trajectory({k: v.copy() for k, v in branch.params.items()}, branch.vocab)
    return base.with_components(policy=policy)


def fit(base, seed, chains, epochs, rehearsal, validation):
    rng = np.random.default_rng(seed)
    held = held_out()
    tutor = Generator(random.Random(seed + 1), False)
    dev = [tutor.chain(10 + i % 6, held) for i in range(validation)]
    held.update(normalized(t.example.text) for chain in dev for t in chain)
    rows = generate(seed, rehearsal, True, held)
    report = dict(rehearsal=len(rows), rounds=[], validation=[], validation_chains=len(dev))
    best = None
    teacher = base
    for stage, count in enumerate([chains, max(1, chains // 2)]):
        fresh, stats = episodes.collect(teacher, seed + stage + 2, count, held)
        stats.update({"training_samples": len(fresh)})
        print("rollout", stage, stats, flush=True)
        report["rounds"].append(dict(stats, teacher=teacher.version))
        rows.extend(fresh)
        branch = extend(teacher.policy or teacher.specialist, rows, rng)
        samples = [
            (
                branch.inputs(t.tokens, t.history),
                branch.modes.index(t.mode),
                [TAGS.index(label) for label in t.example.tags],
                QUESTIONS.index(t.example.question) if t.example.question else -1,
            )
            for t in rows
        ]
        opt = network.Adam(branch.params, rate=0.0018 if stage == 0 else 0.0009)
        for epoch in range(epochs):
            for batch, targets, keys in batches(samples, rng):
                opt.update(branch.params, network.gradients(branch.params, batch, targets, rng, keys))
            model = snapshot(base, branch)
            stats = episodes.evaluate(model, dev)
            score = dict(stats, stage=stage, epoch=epoch + 1)
            report["validation"].append(score)
            print("validation", score, flush=True)
            rank = (
                stats["correct"] + 3 * stats["complete"] - 2 * stats["false_continuations"],
                stats["correct"],
                -stats["after_error"] + stats["recovered"],
            )
            if best is None or rank >= best[0]:
                best = rank, model, score
        teacher = best[1]
    texts = {normalized(t.example.text) for t in rows}
    if texts & held:
        raise ValueError("training overlaps evaluation")
    model = best[1]
    report.update(
        version=model.version,
        selected=best[2],
        samples=len(rows),
        unique_texts=len(texts),
        relations=Counter(t.mode for t in rows),
        trained=sum(v.size for v in model.policy.params.values()),
    )
    return model, report


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--base", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--chains", default=2400, type=int)
    parser.add_argument("--epochs", default=2, type=int)
    parser.add_argument("--rehearsal", default=16000, type=int)
    parser.add_argument("--validation", default=80, type=int)
    parser.add_argument("--seed", default=918, type=int)
    args = parser.parse_args()
    base = Model.load(args.base)
    if (
        not base.specialist
        or base.policy
        or args.out.exists()
        or min(args.epochs, args.chains, args.rehearsal, args.validation) < 1
    ):
        parser.error("expected a focus checkpoint, positive counts and a new directory")
    start = perf_counter()
    model, report = fit(base, args.seed, args.chains, args.epochs, args.rehearsal, args.validation)
    report.update(
        stage="experimental",
        base=base.version,
        seed=args.seed,
        seconds=round(perf_counter() - start, 2),
        code_hash=digest(DATA.parent.rglob("*.py")),
        corpus_hash=corpus_digest(),
        peak_memory_bytes=peak_memory_bytes(),
    )
    args.out.mkdir(parents=True)
    model.save(args.out / "model.npz")
    payload = json.dumps(report, indent=2)
    (args.out / "report.json").write_text(payload + "\n", encoding="utf-8")
    print(payload)


if __name__ == "__main__":
    main()
