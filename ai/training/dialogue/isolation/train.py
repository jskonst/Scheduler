import argparse
import json
import random
from pathlib import Path
from time import perf_counter

import numpy as np

from ai.dialogue import selective
from ai.model import network
from ai.runtime import Model
from ai.training.corpus import DATA, annotate, normalized
from ai.training.dialogue.history.rollout import held_out
from ai.training.dialogue.ranking.data import context
from ai.training.dialogue.selective.data import KEYS, Dialogues, build, templates
from ai.training.dialogue.selective.train import encode
from ai.training.dialogue.tracking.data import Sample
from ai.training.dialogue.tracking.train import batches, mask_lexicon
from ai.training.dialogue.transition.train import measure
from ai.training.metadata import corpus_digest, digest, peak_memory_bytes


def triples(seed, count, excluded, dev=False):
    generator = Dialogues(seed, False, excluded)
    rng = generator.rng
    bank = templates(True, "fields", 2) if dev else templates(False, "isolation", 2)
    result = []
    for _ in range(count):
        frames = [generator.frame() for _ in range(rng.randint(3, 10))]
        h = context(frames)
        for attempt in range(250):
            a, b = rng.sample(KEYS, 2)
            if any(
                not any(mask & (1 << KEYS.index(k)) for mask in h.changes) for k in (a, b) if k != "topic"
            ):
                continue
            if "topic" in (a, b) and len(set(h.topics)) == 1:
                continue
            intro = rng.choice(
                (
                    "давай",
                    "верни",
                    "вернуть хочу",
                    "восстанови",
                    "хочу",
                    "мне бы",
                    "подставь",
                    "а можно",
                    "нужно",
                    "вернём",
                    "можешь вернуть",
                    "возьми",
                    "отмотаем",
                    "покажи",
                )
            )
            first, second = [rng.choice(bank[k, "back"]) for k in (a, b)]
            keep_a, keep_b = [rng.choice(bank[k, "keep"]) for k in (a, b)]
            left = f"{intro} {first}, {keep_b}"
            right = f"{keep_a}, {intro} {second}"
            if rng.random() < 0.5:
                left, right = f"{keep_b}, {intro} {first}", f"{intro} {second}, {keep_a}"
            together = f"{intro} {first} и {second}"
            if any(normalized(t) in excluded for t in (left, right, together)):
                continue
            for text, keys in [(left, (a,)), (right, (b,)), (together, (a, b))]:
                src = dict.fromkeys(KEYS, "keep")
                src.update(dict.fromkeys(keys, "back"))
                result.append(Sample(h, "edit", annotate("free schedule." + h.last + " " + text), src))
            break
        else:
            raise ValueError("unable to create a contrastive triple")
    return result


def refine(base, rows, dev, seed, epochs):
    rng = np.random.default_rng(seed)
    branch = base.selection
    encoded, validation = encode(branch, rows), encode(branch, dev)
    opt = network.Adam(branch.params, rate=0.0014)
    best = None
    scores = []
    for epoch in range(epochs + 1):
        if epoch:
            for inputs, targets in batches(encoded, rng):
                mask_lexicon(inputs, branch.vocab, rng)
                opt.update(branch.params, network.gradients(branch.params, inputs, targets, rng))
        score = measure(branch, validation, selective.MODES)
        scores.append(score)
        print(epoch, score, flush=True)
        rank = score["exact"] + score["edit_exact"] - 3 * score["false_accept"]
        if not best or rank > best[0]:
            best = (
                rank,
                epoch,
                selective.Selective({k: v.copy() for k, v in branch.params.items()}, branch.vocab),
            )
    return best[2], dict(scores=scores, selected_epoch=best[1])


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--base", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--sets", type=int, default=5400)
    parser.add_argument("--epochs", type=int, default=3)
    parser.add_argument("--seed", type=int, default=2240)
    args = parser.parse_args()
    base = Model.load(args.base)
    report = json.loads(args.base.with_name("report.json").read_text(encoding="utf-8"))
    if (
        not base.selection
        or report["version"] != base.version
        or "isolation" in report
        or min(args.sets, args.epochs) < 1
        or args.out.exists()
    ):
        parser.error("expected a selective checkpoint, positive counts and a new directory")
    start = perf_counter()
    train, dev, _ = build(report["seed"], report["chains"], report["validation"][0]["count"] // 10)
    excluded = held_out() | {normalized(r.example.text) for r in dev}
    checks = triples(args.seed + 1, 320, excluded | {normalized(r.example.text) for r in train}, True)
    excluded.update(normalized(r.example.text) for r in checks)
    additional = triples(args.seed, args.sets, excluded)
    rehearsal = random.Random(args.seed).sample(train, min(len(train), args.sets * 4))
    branch, details = refine(base, rehearsal + additional, dev + checks, args.seed, args.epochs)
    model = base.with_components(selection=branch)
    details.update(seed=args.seed, sets=args.sets, rehearsal=len(rehearsal), previous=base.version)
    report.update(
        version=model.version,
        isolation=details,
        samples=len(train) + len(additional),
        unique_texts=len({normalized(t.example.text) for t in train + additional}),
        code_hash=digest(DATA.parent.rglob("*.py")),
        corpus_hash=corpus_digest(),
        seconds=report["seconds"] + round(perf_counter() - start, 2),
        peak_memory_bytes=max(report["peak_memory_bytes"], peak_memory_bytes()),
    )
    args.out.mkdir(parents=True)
    model.save(args.out / "model.npz")
    (args.out / "report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(model.version)


if __name__ == "__main__":
    main()
