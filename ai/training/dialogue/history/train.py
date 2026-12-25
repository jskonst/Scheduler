import argparse
import json
from collections import Counter
from pathlib import Path
from time import perf_counter

import numpy as np

from ai.dialogue import Dialogue, encode, initialize, memory, vocabulary
from ai.model import features, network
from ai.runtime import Model
from ai.schema import QUESTIONS, TAGS, decode
from ai.training.corpus import DATA
from ai.training.dialogue.history import sequences
from ai.training.dialogue.history.data import build
from ai.training.metadata import corpus_digest, digest, peak_memory_bytes


def batches(samples, rng, size=64):
    rng.shuffle(samples)
    samples.sort(key=lambda row: len(row[0]) // 4)
    for start in range(0, len(samples), size):
        rows, modes, tags, questions, *extra = zip(*samples[start : start + size])
        inputs = features.batch(rows)
        action = np.broadcast_to(np.array(modes), inputs.shape[:2])
        slots = np.zeros(inputs.shape[:2], dtype=np.int32)
        for i, labels in enumerate(tags):
            slots[: len(labels), i] = labels
        targets = (action, slots, np.array(questions))
        if extra:
            targets += (np.array(extra[1]),)
        yield inputs, targets, memory.keys(extra[0]) if extra else None


def measure(branch, samples, *, reliability=False):
    squared = 0.0
    exact = boundaries = errors = 0
    for t in samples:
        row = t.example
        result = branch.predict(t.tokens, t.history)
        if reliability:
            score = result["confidence"]
            if result["relation"] != "pass":
                score = min(score, result["question_confidence"])
            right = result["relation"] == t.mode and (
                t.mode == "pass"
                or (
                    result["question"] == row.question
                    and result.get("reference", 0) == getattr(t, "reference", 0)
                    and result["actions"] == decode(t.tokens, row.intents, row.tags)
                )
            )
            squared += (score - right) ** 2
        if t.mode == "pass":
            boundaries += 1
            errors += result["relation"] != "pass"
            exact += result["relation"] == "pass"
        else:
            exact += (
                result["relation"] == t.mode
                and result["question"] == row.question
                and result["actions"] == decode(t.tokens, row.intents, row.tags)
                and result.get("reference", 0) == getattr(t, "reference", 0)
            )
    stats = dict(count=len(samples), exact=exact, boundaries=boundaries, false_continuations=errors)
    if reliability:
        stats["brier"] = squared / len(samples)
    return stats


def fit(train, dev, seed, epochs, long=False, *, specialist=None, reliability=False):
    rng = np.random.default_rng(seed)
    vocab = vocabulary(train)
    branch = memory.Memory if long else Dialogue
    init = memory.initialize if long else initialize
    if specialist:
        branch, init = specialist
    params = init(len(vocab), rng)
    samples = [
        (
            encode(vocab, t.tokens, t.history),
            branch.modes.index(t.mode),
            [TAGS.index(label) for label in t.example.tags],
            QUESTIONS.index(t.example.question) if t.example.question else -1,
        )
        + ((t.history, t.reference - 1) if long else ())
        for t in train
    ]
    optimizer = network.Adam(params, rate=0.0035)
    best = None
    for epoch in range(1, epochs + 1):
        for inputs, targets, keys in batches(samples, rng):
            optimizer.update(params, network.gradients(params, inputs, targets, rng, keys))
        score = measure(branch(params, vocab), dev, reliability=reliability)
        print(epoch, score, flush=True)
        rank = (score["exact"], -score["false_continuations"], -score.get("brier", 0.0))
        if best is None or rank > best[0]:
            best = rank, epoch, score, branch({k: v.copy() for k, v in params.items()}, vocab)
    return best[1:]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--base", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--chains", default=7000, type=int)
    parser.add_argument("--epochs", default=6, type=int)
    parser.add_argument("--seed", default=42, type=int)
    parser.add_argument("--long", action="store_true")
    args = parser.parse_args()
    base = Model.load(args.base)
    if args.long:
        if not base.conversation or base.recall:
            parser.error("expected a short dialogue model without a memory head")
    elif base.conversation or "question" not in base.params:
        parser.error("expected a single-turn question classifier")
    if min(args.epochs, args.chains) < 1 or args.out.exists():
        parser.error("specify positive training counts and a new output directory")
    start = perf_counter()
    code_hash = digest(DATA.parent.rglob("*.py"))
    corpus_hash = corpus_digest()
    chains, validation = (sequences.build if args.long else build)(args.seed, args.chains)
    train = [t for chain in chains for t in chain]
    dev = [t for chain in validation for t in chain]
    epoch, score, branch = fit(train, dev, args.seed, args.epochs, args.long)
    model = base.with_components(recall=branch) if args.long else base.with_components(conversation=branch)
    frozen = sum(v.size for v in base.params.values())
    if base.conversation:
        frozen += sum(v.size for v in base.conversation.params.values())
    report = dict(
        stage="experimental",
        version=model.version,
        base=base.version,
        seed=args.seed,
        epochs=args.epochs,
        selected_epoch=epoch,
        code_hash=code_hash,
        corpus_hash=corpus_hash,
        training_chains=len(chains),
        train=len(train),
        validation=score,
        unique_pairs=len({(t.history, t.example.text) for t in train}),
        unique_texts=len({t.example.text for t in train}),
        relations=Counter(t.mode for t in train),
        lengths=Counter(map(len, chains)),
        references=Counter(t.reference for t in train if getattr(t, "reference", 0)),
        frozen=frozen,
        trained=sum(v.size for v in branch.params.values()),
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
