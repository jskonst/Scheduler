import argparse
import json
import random
from collections import Counter, defaultdict
from dataclasses import replace
from pathlib import Path
from time import perf_counter

import numpy as np

from ai.dialogue import BREAKS, EVIDENCE, LESSON, LIMIT, LIVE, doubts, vocabulary
from ai.model import network
from ai.runtime import Model
from ai.schema import QUESTIONS, TAGS, decode
from ai.training.corpus import DATA, DIALOGUE_DATA, lines, normalized
from ai.training.dialogue.history.rollout import Tutor, held_out
from ai.training.dialogue.history.sequences import Frame, state
from ai.training.dialogue.history.train import batches
from ai.training.metadata import corpus_digest, digest, peak_memory_bytes

TOPICS = (
    "первую пару",
    "последнюю пару",
    "окна",
    "перерывы",
    "обед",
    "количество пар",
    "расписание целиком",
    "начало дня",
    "конец пар",
    "первое занятие",
    "последнее занятие",
    "сколько занятий",
    "когда домой",
    "начало занятий",
    "первую",
    "последнюю",
    "окно",
    "еду",
)


def examples(seed, amount, training, excluded):
    rng = random.Random(seed)
    tutor = Tutor(rng, training)
    templates = defaultdict(list)
    for line in lines(DIALOGUE_DATA / "confidence" / ("doubts.txt" if training else "doubts_dev.txt")):
        key, text = line.split(" ", 1)
        templates[key].append(text)
    if training:
        for line in lines(DIALOGUE_DATA / "confidence" / "doubt_pairs.txt"):
            key, text = line.split(" ", 1)
            templates[key].append(text)
        for field in doubts.FIELDS:
            for glue in (" или ", " либо ", ", а может ", " или лучше ", " или всё-таки "):
                for filler in ("", "у " if field == "group" else "на "):
                    first = filler + "{" + field + "}"
                    second = filler + "{" + field + ".second}"
                    templates[field].extend([first + glue + second, "или " + first + glue + second])
            for connector in (", а ", ", нужно ", ", а лучше ", ", возьми ", ", а именно ", ", "):
                tutor.extra[field].extend(
                    [
                        "не {scope}" + connector + "{" + field + "}",
                        "{" + field + "}" + connector + "не {scope}",
                    ]
                )
    tutor.values[
        "date"
    ] += "среда среду четверг понедельник вторник пятница пятницу суббота субботу воскресенье".split()
    pick = rng.choice
    rows = []
    kinds = ("date", "group", "minutes", "kind", "same", "outside", "ordinary", "correct", "detail", "pass")
    weights = (11, 11, 11, 10, 10, 9, 15, 15, 5, 6)
    if training:
        kinds += ("carry_minutes",)
        weights += (4,)
    while len(rows) < amount:
        key = rng.choices(kinds, weights)[0]
        field = key if key in doubts.FIELDS else pick(doubts.FIELDS)
        if key == "carry_minutes":
            field = "minutes"
        topics = QUESTIONS
        if key == "detail":
            topics = sorted(LESSON)
        if key in ("date", "minutes", "same", "correct", "carry_minutes"):
            if field == "minutes":
                topics = sorted(BREAKS)
            elif field == "date":
                topics = [q for q in QUESTIONS if q not in LIVE]
        topic = pick(topics)
        duration = (
            pick(tutor.values["minutes"])
            if topic in BREAKS and (field == "minutes" or rng.random() < 0.6)
            else ""
        )
        frames = [Frame(topic, pick(tutor.values["group"]), pick(tutor.values["date"]), duration)]
        frames.extend(Frame(pick(QUESTIONS)) for _ in range(rng.randrange(LIMIT)))
        history = state(frames)
        fields = {}
        for name, values in tutor.values.items():
            fields[name] = pick(values)
            fields[name + ".second"] = tutor.choose(values, fields[name])
        fields["scope"] = fields[field + ".second"]
        mode = "pass"
        if key == "ordinary":
            row = tutor.prompt(frames)
            if normalized(row.example.text) not in excluded:
                mode = row.mode if row.mode in ("carry", "detail", "repair") else "pass"
                fact = pick(EVIDENCE) if mode != "repair" and rng.random() < 0.4 else ""
                rows.append(replace(row, mode=mode, history=replace(history, evidence=fact)))
            continue
        if key == "detail":
            mode = key
            text = pick(tutor.forms[key] + tutor.extra[key] + templates[key])
        elif key == "carry_minutes":
            text = pick(templates[key])
            mode = "carry"
        elif key == "correct":
            text = pick(tutor.forms[field] + tutor.extra[field])
            mode = "repair" if "{scope}" in text else "carry"
        elif key == "same":
            text = pick(templates["same_" + field])
            mode = "check_" + field
        else:
            text = pick(templates[key])
            if key == "kind":
                left, right = rng.sample(TOPICS, 2)
                text = text.replace("@", left).replace("~", right)
            if key in (*doubts.FIELDS, "kind"):
                mode = "ask_" + key
            elif key == "outside":
                mode = "outside"
        if training and key != "ordinary":
            if rng.random() < 0.43:
                text = (
                    pick(
                        (
                            "а вот",
                            "давай",
                            "да нет",
                            "погоди",
                            "если",
                            "только",
                            "нет",
                            "а можно",
                            "так значит",
                            "хочу",
                            "по-моему",
                            "посмотри",
                            "проверь",
                            "я думаю",
                        )
                    )
                    + " "
                    + text
                )
            if rng.random() < 0.46:
                text += pick(
                    (
                        " пожалуйста",
                        " ещё раз",
                        " посмотри",
                        ", кажется",
                        " перепроверь",
                        " вообще",
                        " нужно узнать",
                        " мне надо",
                        " скажи",
                        " вроде бы",
                        " теперь",
                        " получается",
                        " у них",
                        " я спрашивал",
                        " я хотел",
                        " по расписанию",
                        " что выходит",
                    )
                )
        row = tutor.example(history, mode, topic, text, fields)
        if normalized(row.example.text) in excluded:
            continue
        if key == "same":
            for fact, label in (("other_", "check_"), ("same_", "agree_")):
                rows.append(replace(row, mode=label + field, history=replace(history, evidence=fact + field)))
        else:
            fact = ""
            if "{" + field + "}" in text and "{scope}" not in text and ".second}" not in text:
                fact = pick(("same_", "other_")) + field
            rows.append(replace(row, history=replace(history, evidence=fact)))
    return rows


def build(seed, amount, dev_size=900):
    excluded = held_out()
    dev = examples(seed + 1, dev_size, False, excluded)
    excluded.update(normalized(t.example.text) for t in dev)
    return examples(seed, amount, True, excluded), dev


def validate(model, dev):
    correct = exact = false_asks = pairs = paired = 0
    prev = False
    for t in dev:
        turn = model.predict(t.tokens, t.history)
        hit = turn["relation"] == t.mode
        correct += hit
        if t.mode.startswith("agree_"):
            pairs += 1
            paired += hit and prev
        prev = hit
        if not t.mode.startswith(("ask_", "check_")):
            false_asks += turn["relation"].startswith(("ask_", "check_")) and turn["certainty"] >= 0.75
        tags = [s for a in turn["actions"] for s in a["slots"]]
        expected = [s for a in decode(t.tokens, t.example.intents, t.example.tags) for s in a["slots"]]
        exact += hit and (t.mode in ("pass", "outside") or tags == expected)
    return dict(
        count=len(dev), correct=correct, exact=exact, false_asks=false_asks, pairs=pairs, paired=paired
    )


def train(train, dev, seed, epochs):
    rng = np.random.default_rng(seed)
    vocab = vocabulary(train)
    for code in EVIDENCE:
        vocab["fact:" + code] = len(vocab) + 1
    for name in (*doubts.CUES, "codes"):
        vocab["cue:" + name] = len(vocab) + 1
    params = doubts.initialize(len(vocab), rng)
    samples = [
        (
            doubts.inputs(vocab, t.tokens, t.history),
            doubts.MODES.index(t.mode),
            [TAGS.index(label) for label in t.example.tags],
            QUESTIONS.index(t.example.question) if t.example.question else -1,
        )
        for t in train
    ]
    optimizer = network.Adam(params, rate=0.0035)
    best = None
    for epoch in range(1, epochs + 1):
        for inputs, targets, _ in batches(samples, rng):
            optimizer.update(params, network.gradients(params, inputs, targets, rng))
        score = validate(doubts.Clarifier(params, vocab), dev)
        print(epoch, score, flush=True)
        rank = score["exact"] - score["false_asks"], score["paired"]
        if best is None or rank > best[0]:
            best = rank, epoch, score, doubts.Clarifier({k: v.copy() for k, v in params.items()}, vocab)
    return best[1:]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--base", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--size", default=40000, type=int)
    parser.add_argument("--epochs", default=6, type=int)
    parser.add_argument("--seed", default=413, type=int)
    args = parser.parse_args()
    base = Model.load(args.base)
    if not base.recovery or base.clarifier or args.out.exists() or min(args.epochs, args.size) < 1:
        parser.error("expected a recovery model, new directory and positive counts")
    start = perf_counter()
    code_hash = digest(DATA.parent.rglob("*.py"))
    corpus_hash = corpus_digest()
    rows, dev = build(args.seed, args.size)
    epoch, score, branch = train(rows, dev, args.seed, args.epochs)
    model = base.with_components(clarifier=branch)
    report = dict(
        stage="experimental",
        version=model.version,
        base=base.version,
        seed=args.seed,
        epochs=args.epochs,
        selected_epoch=epoch,
        code_hash=code_hash,
        corpus_hash=corpus_hash,
        train=len(rows),
        validation=score,
        relations=Counter(t.mode for t in rows),
        unique_pairs=len({(t.history, normalized(t.example.text)) for t in rows}),
        unique_texts=len({normalized(t.example.text) for t in rows}),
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
