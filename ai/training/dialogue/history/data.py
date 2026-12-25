import json
import random
import re
from collections import defaultdict
from dataclasses import dataclass

from ai.dialogue import BREAKS, LESSON, LIVE, MODES, History
from ai.schema import QUESTIONS
from ai.training.corpus import (
    DATA,
    DIALOGUE_DATA,
    DIALOGUE_TESTS,
    Example,
    annotate,
    augment,
    dataset,
    evaluation_sets,
    lines,
    normalized,
)


@dataclass(frozen=True)
class Turn:
    history: History
    mode: str
    example: Example

    @property
    def tokens(self):
        return self.example.tokens

    def advance(self):
        q = self.example.question
        if not q:
            return History()
        duration = "B-minutes" in self.example.tags or (
            self.mode in ("carry", "own") and self.history.duration
        )
        pending = "minutes" if q == "lunch" and not duration else ""
        return History(q, self.history.last, pending, q in LESSON, duration)


def templates(filename):
    result = defaultdict(list)
    for row in lines(DIALOGUE_DATA / "history" / filename):
        mode, question, text = row.split(" ", 2)
        if mode not in (*MODES, "duration") or question not in (*QUESTIONS, "-", "*"):
            raise ValueError(row)
        result[mode].append((question, text))
    return result


def make_turn(history, mode, pairs, values, rng, training):
    q, text = rng.choice(pairs)
    if q == "*":
        q = history.last
    action = "unknown" if q == "-" else "next_lesson." + q if q in LIVE else "schedule." + q
    fields = {k: rng.choice(v) for k, v in values.items()}
    text = re.sub(r"\bна \{date\}", "{date}", text)
    if fields["minutes"] == "полчаса":
        text = re.sub(r"\{minutes\} (?:минут[ыау]?|мин)\b", "{minutes}", text)
    example = annotate("free " + action + " " + text, fields)
    if training:
        example = augment(example, rng, rng.choice([0, 0, 1, 2, 3, 8]))
    return Turn(history, "carry" if mode == "duration" else mode, example)


def generate(templates, values, rng, count, training, roots=(), negatives=()):
    for _ in range(count):
        history = History()
        chain = []
        for i in range(5):
            if not history.last:
                mode = "new"
            else:
                modes = ["carry"] * 4 + ["follow"] * 5 + ["own", "new"]
                if history.selected:
                    modes += ["detail"] * 3
                if history.last in BREAKS:
                    modes += ["duration"] * 5
                modes += ["pass"] * (6 if i == 4 else 1)
                mode = rng.choice(modes)
            if mode == "new" and roots and rng.random() < 0.5:
                turn = Turn(history, "new", rng.choice(roots))
            elif mode == "pass" and negatives and rng.random() < 0.6:
                turn = Turn(history, mode, rng.choice(negatives))
            else:
                pairs = templates[mode]
                if mode in ("carry", "own") and history.last == "current":
                    pairs = [p for p in pairs if "{date}" not in p[1]]
                turn = make_turn(history, mode, pairs, values, rng, training)
            if (
                training
                and history.last
                and turn.mode == "new"
                and not any(tag in ("B-date", "B-group") for tag in turn.example.tags)
            ):
                turn = Turn(history, "follow", turn.example)
            chain.append(turn)
            history = turn.advance()
        yield chain


def reserved_texts():
    held = {normalized(annotate(line).text) for rows in evaluation_sets().values() for _, line in rows}
    held.update(normalized(annotate(line).text) for line in lines("dev.txt"))
    for name in (
        "legacy",
        "unseen",
        "recheck",
        "field16",
        "field17",
        "field18",
        "field19",
        "field20",
        "field21",
        "field21b",
        "field22",
        "field22fault",
        "field23",
        "field23b",
        "field23c",
        "field23d",
        "field24",
        "field24fault",
        "mistakes",
        "reorder",
    ):
        held.update(normalized(line.split("\t")[1]) for line in lines(DIALOGUE_TESTS / (name + ".tsv")))
    return held


def build(seed=42, count=5000):
    base, _ = dataset()
    roots = [
        e
        for e in base
        if e.question
        and set(e.tags) <= {"O", "B-date", "I-date", "B-group", "I-group", "B-minutes", "I-minutes"}
    ]
    negatives = [e for e in base if set(e.intents).isdisjoint({"schedule", "next_lesson"})]
    train, dev = templates("train.txt"), templates("dev.txt")
    for mode, pairs in templates("continuations.txt").items():
        train[mode].extend(pairs)
    values = json.loads((DATA / "values.json").read_text(encoding="utf-8"))
    values = {
        "date": values["date.day"][:15] + ["на завтра", "на пятницу", "на четверг", "на субботу"],
        "minutes": values["minutes"] + ["полчаса", "тридцать пять", "сорок пять"],
        "group": values["group"] + [f"{i}/{j}" for i in range(1, 7) for j in (236, 317, 419)],
    }
    rng = random.Random(seed)
    held = reserved_texts()
    validation = list(generate(dev, values, rng, 120, False))
    validation = [c for c in validation if all(normalized(t.example.text) not in held for t in c)]
    held.update(normalized(t.example.text) for c in validation for t in c)
    training = []
    for chain in generate(train, values, rng, count * 2, True, roots, negatives):
        if all(normalized(t.example.text) not in held for t in chain):
            training.append(chain)
        if len(training) == count:
            break
    if len(training) < count or not validation:
        raise ValueError("insufficient disjoint dialogue examples")
    return training, validation
