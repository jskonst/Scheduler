import random

from ai.dialogue import LIMIT, History
from ai.dialogue.origin import FIELDS, events
from ai.training.corpus import annotate, augment, normalized
from ai.training.dialogue.history.rollout import held_out
from ai.training.dialogue.tracking.data import FORMS, Sample

TOPICS = ("day", "count", "first", "last", "span", "gaps")
DAYS = (
    "завтра",
    "сегодня",
    "понедельник",
    "пятницу",
    "среду",
    "четверг",
    "субботу",
    "вторник",
    "воскресенье",
)


from ai.training.corpus import bank


def examples(seed, count, exclude, dev=False):
    rng = random.Random(seed)
    forms = bank("corrections/origin")
    if dev:
        forms.update(bank("corrections/origin_dev"))

    def get(name):
        return rng.choice(forms[name])

    rows = []
    for i in range(count):
        mode = (
            "locate",
            "undo",
            "replace",
            "contrast",
            "locate",
            "undo",
            "pass",
            "pass",
            "doubt",
            "contrast",
        )[i % 10]
        for _ in range(500):
            key = rng.choice(FIELDS[:3] if mode in ("replace", "contrast") else FIELDS)
            other = rng.choice([f for f in FIELDS if f != key])
            male = mode in ("locate", "undo") and rng.random() < 0.5
            text = get(mode + ("_m" if male else "")).replace("@", get(("male." if male else "") + key))
            text = text.replace("$", get(other))
            if mode in ("replace", "contrast"):
                if key == "group":
                    pool = [
                        rng.choice(("ИТ-", "ЭК-", "СМ-", str(rng.randint(1, 6)) + "/"))
                        + str(rng.randint(11, 999))
                        for _ in range(6)
                    ]
                elif key == "date":
                    pool = DAYS
                else:
                    pool = FORMS[rng.choice(("dat", "acc"))].split()
                new, wrong = rng.sample(pool, 2)
                text = text.replace("#", "{" + key + ":" + new + "}").replace("%", wrong)
            if rng.random() < 0.76:
                text = (
                    rng.choice(
                        (get("ago") + " ", get("prefix") + " ", get("prefix") + " " + get("ago") + " ")
                    )
                    + text
                )
            if rng.random() < 0.57:
                text += ", " + get("tail")
            row = annotate("free schedule " + text)
            if not dev:
                row = augment(row, rng, rng.choice((0, 0, 0, 1, 2, 3, 0, 8)))
            if normalized(row.text) not in exclude:
                break
        else:
            raise ValueError(mode)
        topics = tuple(rng.choices(TOPICS, k=rng.randint(2, LIMIT)))
        h = History(
            last=topics[0],
            previous=topics[1],
            topics=topics,
            selected=rng.random() < 0.45,
            group_active=rng.random() < 0.85,
            subject_active=rng.random() < 0.4,
            other_day=rng.random() < 0.72,
        )
        rows.append(Sample(h, "replace" if mode == "contrast" else mode, row, {"field": key}))
    return rows


def build(seed, size, validation):
    excluded = held_out()
    dev = examples(seed + 1, validation, excluded, True)
    excluded.update(normalized(r.example.text) for r in dev)
    return examples(seed, size, excluded), dev


def timeline(seed, count, dev=False):
    rng = random.Random(seed)
    rows = []
    for i in range(count):
        mode = ("locate", "undo", "replace")[i % 3]
        field = rng.choice(FIELDS)
        bit = 1 << FIELDS.index(field)
        length = rng.randint(8, LIMIT) if dev else rng.randint(2, LIMIT)
        root = rng.randrange(length)
        path = []
        labels = [0] * length
        for j in range(length):
            event = (
                rng.choice((1, 2, 3, 6, 7))
                if j == root
                else (0 if j < root else rng.choice((0, 1, 2, 3, 6, 7)))
            )
            if j == length - 1:
                event &= ~1
            if j == root:
                if mode == "replace":
                    labels[j] = 3
                elif event & 4:
                    labels[j] = 1
                elif mode == "undo" and event == 1:
                    labels[j] = 2
            changed, marked = rng.randrange(16) & ~bit, rng.randrange(16) & ~bit
            mismatch = marked & rng.randrange(16)
            value = (changed if j + 1 < length else 0) | (marked << 4) | (mismatch << 8)
            path.append(value | bit * ((event & 1) + ((event & 2) << 3) + ((event & 4) << 6)))
        rows.append((events(path, field, mode), labels))
    return rows
