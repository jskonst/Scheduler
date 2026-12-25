import argparse
import json
import random
from collections import Counter, defaultdict
from dataclasses import replace
from pathlib import Path

from ai.dialogue import BREAKS, LESSON, LIMIT, LIVE, focus
from ai.runtime import Model
from ai.schema import QUESTIONS
from ai.training.corpus import DATA, DIALOGUE_DATA, lines, normalized
from ai.training.dialogue.history.rollout import Tutor, held_out
from ai.training.dialogue.history.sequences import Frame, state
from ai.training.dialogue.history.train import fit
from ai.training.metadata import corpus_digest, digest


def templates():
    groups = defaultdict(list)
    for line in lines(DIALOGUE_DATA / "confidence" / "focus.txt"):
        mode, topic, text = line.split(" ", 2)
        if mode not in (*focus.MODES, "duration") or topic not in (*QUESTIONS, "*", "-"):
            raise ValueError(line)
        groups[mode, topic].append(text)
    return groups


def generate(seed, count, training, excluded):
    rng = random.Random(seed)
    tutor = Tutor(rng, training)
    groups = templates()
    choices = [
        (m, q, text)
        for (m, q), phrases in groups.items()
        for i, text in enumerate(phrases)
        if (i % 9 != 0) == training
    ]
    number = "одну две три четыре пять шесть семь восемь девять".split()
    tutor.values["minutes"] += [f"{a} {b}" for a in ("двадцать", "тридцать", "сорок") for b in number]
    rows = []
    for _ in range(count * 5):
        if len(rows) == count:
            break
        mode, topic, text = rng.choice(choices)
        current = rng.choice(QUESTIONS)
        if mode == "duration" or mode == "ask_minutes" or mode == "repair" and "{minutes}" in text:
            current = rng.choice(sorted(BREAKS))
        elif mode == "detail":
            current = topic if topic != "*" else rng.choice(sorted(LESSON))
        elif ("{date}" in text or mode == "ask_date") and current in LIVE:
            current = rng.choice([q for q in QUESTIONS if q not in LIVE])
        duration = rng.choice(tutor.values["minutes"]) if current in BREAKS and rng.random() < 0.6 else ""
        frames = [
            Frame(current, rng.choice(tutor.values["group"]), rng.choice(tutor.values["date"]), duration)
        ]
        frames.extend(Frame(rng.choice(QUESTIONS)) for _ in range(rng.randrange(LIMIT)))
        if rng.random() < 0.32:
            if len(frames) == 1 or rng.random() < 0.18:
                step = tutor.generate(frames, "new")
            elif len({f.topic for f in frames}) > 1 and rng.random() < 0.28:
                step = tutor.generate(frames, "recall")
            else:
                step = tutor.generate(frames, rng.choice(("follow", "repair", "pass", "carry", "own")))
        else:
            fields = {k: rng.choice(v) for k, v in tutor.values.items()}
            if mode == "recall":
                if not any(f.topic != current for f in frames):
                    continue
                topic = rng.choice([f.topic for f in frames if f.topic != current])
                text = text.replace("@", rng.choice(tutor.topics[topic, "about"]))
            if topic == "*":
                topic = current
            if mode == "repair":
                name = next(k for k in ("group", "date", "minutes") if "{" + k + "}" in text)
                fields["scope"] = getattr(frames[0], name) or rng.choice(tutor.values[name])
                if fields["scope"] == fields[name]:
                    continue
            if mode == "duration":
                mode = "carry"
            if training and rng.random() < 0.38:
                text = (
                    rng.choice(
                        ("а ", "и ", "тогда ", "давай ", "ой ", "теперь ", "ну ", "погоди ", "слушай ")
                    )
                    + text
                )
            if training and rng.random() < 0.36:
                text += rng.choice(
                    (" плиз", " у них", " получается", " пожалуйста", " тогда", " вообще", " всё же", " там")
                )
            history = state(frames)
            step = tutor.example(history, mode, topic, text, fields)
            if mode == "recall":
                step = replace(step, reference=history.topics.index(topic) + 1)
        if normalized(step.example.text) not in excluded:
            rows.append(step)
    if len(rows) != count:
        raise ValueError("insufficient disjoint focus data")
    return rows


def build(seed, size, validation=1200):
    reserved = held_out()
    dev = generate(seed + 1, validation, False, reserved)
    reserved.update(normalized(s.example.text) for s in dev)
    return generate(seed, size, True, reserved), dev


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--base", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--size", type=int, default=80000)
    parser.add_argument("--epochs", type=int, default=6)
    parser.add_argument("--seed", type=int, default=917)
    args = parser.parse_args()
    base = Model.load(args.base)
    if not base.judge or base.specialist or args.out.exists() or min(args.epochs, args.size) < 1:
        parser.error("expected a calibrated checkpoint, new directory and positive counts")
    rows, dev = build(args.seed, args.size)
    epoch, score, branch = fit(rows, dev, args.seed, args.epochs, specialist=(focus.Focus, focus.initialize))
    model = base.with_components(specialist=branch)
    report = dict(
        stage="experimental",
        version=model.version,
        base=base.version,
        seed=args.seed,
        train=len(rows),
        epochs=args.epochs,
        selected_epoch=epoch,
        validation=score,
        relations=Counter(t.mode for t in rows),
        unique_texts=len({normalized(t.example.text) for t in rows}),
        code_hash=digest(DATA.parent.rglob("*.py")),
        corpus_hash=corpus_digest(),
    )
    args.out.mkdir(parents=True)
    model.save(args.out / "model.npz")
    (args.out / "report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(report)


if __name__ == "__main__":
    main()
