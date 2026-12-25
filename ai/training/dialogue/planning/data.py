import random
from dataclasses import replace

import numpy as np

from ai.dialogue import LIMIT
from ai.dialogue.planning.candidates import ASK, DEFER, HOLD, TOPICS, Plan, options
from ai.schema import tokenize
from ai.training.corpus import annotate, bank, normalized
from ai.training.dialogue.history.rollout import held_out
from ai.training.dialogue.opening.data import COURSES
from ai.training.dialogue.subjects.data import VALID
from ai.training.dialogue.switching.data import generate, memory

ADDED = (
    "инженерии знаний",
    "физике плазмы",
    "охране труда и промышленной безопасности",
    "экономике предприятия",
    "механике сплошных сред",
    "основам программирования на языке Python",
    "диагностике машин и оборудования",
    "введению в теорию чисел",
    "дискретной математике и логике",
    "праву социального обеспечения",
    "обработке и передаче сигналов",
    "сопротивлению материалов",
    "технологии металлов и сварке",
    "математическим методам в экономике",
    "технологии производства и ремонта",
    "гидрологии суши",
    "программированию на языке высокого уровня",
    "искусству и культуре Востока",
    "микробиологии почв",
    "строительству зданий и сооружений",
    "системам управления базами данных",
    "географии мирового хозяйства",
)
ACCUSATIVE = (
    "инженерию знаний",
    "физику плазмы",
    "охрану труда и промышленную безопасность",
    "экономику предприятия",
    "механику сплошных сред",
    "основы программирования на языке Python",
    "диагностику машин и оборудования",
    "введение в теорию чисел",
    "дискретную математику и логику",
    "право социального обеспечения",
    "обработку и передачу сигналов",
    "сопротивление материалов",
    "технологию металлов и сварку",
    "математические методы в экономике",
    "технологию производства и ремонта",
    "гидрологию суши",
    "программирование на языке высокого уровня",
    "искусство и культуру Востока",
    "микробиологию почв",
    "строительство зданий и сооружений",
    "системы управления базами данных",
    "географию мирового хозяйства",
)
GENITIVE = {"среду": "среды", "четверг": "четверга", "пятницу": "пятницы", "субботу": "субботы"}


def inflect(example):
    tokens = example.tokens
    i = example.tags.index("B-date")
    if tokens[i].key not in GENITIVE or i == 0:
        return example
    text = (
        example.text[: tokens[i - 1].start] + "для " + GENITIVE[tokens[i].key] + example.text[tokens[i].end :]
    )
    return replace(example, text=text, tokens=tokenize(text))


def target(turn):
    if turn.mode == "ask":
        return ASK
    if turn.mode == "pass":
        return DEFER
    tags = turn.example.tags

    def position(name):
        tag = "B-" + name
        return tags.index(tag) if tag in tags else None

    i = position("subject")
    subject = HOLD if turn.mode == "retain" else None
    if i is not None:
        subject = (i, i + 1 + tags.count("I-subject"))
    return Plan("apply", turn.expected.topic, position("group"), position("date"), subject)


def dataset(seed, count, excluded, dev=False):
    rng = random.Random(seed)
    forms = bank("planning/planning_dev" if dev else "planning/planning")
    courses = (
        VALID if dev else COURSES + tuple((None, s, a, None) for s, a in zip(ADDED, ACCUSATIVE, strict=True))
    )
    for chain in generate(seed, count, excluded, forms, courses):
        trail = []
        for turn in chain:
            if "B-date" in turn.example.tags and rng.random() < 0.32:
                turn = replace(turn, example=inflect(turn.example))
            state = memory(trail)
            if normalized(turn.example.text) not in excluded:
                gold = target(turn)
                yield turn.example, state, gold
                if not trail and gold.subject and rng.random() < 0.55:
                    start, end = gold.subject
                    text = turn.example.text
                    phrase = text[turn.example.tokens[start].start : turn.example.tokens[end - 1].end]
                    pattern = rng.choice(forms[gold.topic])
                    sample = annotate(
                        "free schedule." + gold.topic + " " + pattern.replace("@", "{subject}"),
                        {"subject": phrase},
                    )
                    if normalized(sample.text) not in excluded:
                        yield sample, state, target(replace(turn, example=sample))
                if (
                    trail
                    and gold.mode == "apply"
                    and rng.random() < (0.75 if turn.sources["topic"] == "keep" else 0.22)
                ):
                    other = rng.choice([t for t in TOPICS if t != state.last])
                    changed = replace(trail[0], topic=other)
                    expected = replace(gold, topic=other) if turn.sources["topic"] == "keep" else gold
                    yield turn.example, memory([changed, *trail[1:]]), expected
            if turn.mode not in ("ask", "pass") and (not trail or trail[0] != turn.expected):
                trail.insert(0, turn.expected)
                del trail[LIMIT:]


def splits(seed, size, validation):
    excluded = held_out()
    dev = list(dataset(seed + 1, validation, excluded, True))
    excluded.update(normalized(e.text) for e, _, _ in dev)
    return list(dataset(seed, size, excluded)), dev


def encode(items):
    result = []
    for example, state, gold in items:
        plans, x = options(tuple(t.key for t in example.tokens), state)
        if gold not in plans:
            raise ValueError(f"unreachable plan: {example.text} {gold}")
        result.append((x, plans.index(gold)))
    return result


def batches(rows, size=128):
    rows = sorted(rows, key=lambda r: len(r[0]))
    for offset in range(0, len(rows), size):
        batch = rows[offset : offset + size]
        x = np.zeros((len(batch), *batch[-1][0].shape), dtype=batch[0][0].dtype)
        valid = np.zeros(x.shape[:2], dtype=bool)
        for i, (row, _) in enumerate(batch):
            x[i, : len(row)] = row
            valid[i, : len(row)] = True
        yield x, valid, np.array([label for _, label in batch])
