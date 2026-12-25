import random

from ai.dialogue import LIMIT, History
from ai.dialogue.audit import events
from ai.dialogue.tracking import FIELDS
from ai.training.corpus import annotate, augment, bank, normalized
from ai.training.dialogue.history.rollout import held_out
from ai.training.dialogue.origin.data import DAYS, TOPICS
from ai.training.dialogue.tracking.data import Sample, values

EXTRA = (
    "матанализу",
    "терверу",
    "физре",
    "англу",
    "проге",
    "вышмату",
    "цифровой схемотехнике",
    "операционным системам",
    "алгоритмам и структурам данных",
    "компьютерным сетям",
    "бухгалтерскому учёту",
    "электротехнике",
    "дискретке",
    "инязу",
    "теории автоматов",
    "информационной безопасности",
    "линалу",
)
KINDS = (
    "first",
    "last",
    "count",
    "day",
    "current",
    "next",
    "count_sub",
    "day_sub",
    "first_sub",
    "last_sub",
    "carry",
    "pass",
    "pass",
    "count_sub",
    "day",
    "first",
    "count",
    "carry",
    "pass",
)


def samples(seed, count, exclude, dev=False):
    rng = random.Random(seed)
    choose = rng.choice
    forms = bank("corrections/audit_dev" if dev else "corrections/audit")
    pool = values(not dev)
    if not dev:
        pool["subject.dat"].extend(EXTRA)
    rows = []
    for i in range(count):
        kind = KINDS[i % len(KINDS)]
        mode = kind if kind in ("pass", "carry") else "request"
        active = mode == "carry" or rng.random() < 0.52
        hist = History()
        if active:
            topics = tuple(rng.choices(TOPICS[:4], k=rng.randint(2, LIMIT)))
            hist = History(
                last=topics[0],
                previous=topics[1],
                topics=topics,
                selected=rng.random() < 0.4,
                group_active=rng.random() < 0.83,
                other_day=rng.random() < 0.67,
                subject_active=rng.random() < 0.7,
            )
        q = hist.last if mode == "carry" else kind.split("_")[0]
        live = q in ("current", "next")
        action = "unknown" if mode == "pass" else ("next_lesson." if live else "schedule.") + q
        for _ in range(500):
            words = choose(forms[kind])
            parts = [words]
            day = choose(DAYS)
            if mode == "request":
                if not live and rng.random() < 0.83:
                    if rng.random() < 0.18:
                        parts.append(
                            choose(
                                (
                                    "на {date:завтрашний} день",
                                    "за {date:сегодняшний} день",
                                    "{date:завтрашнее}",
                                    "{date:сегодняшнее}",
                                    "в {date:эту пятницу}",
                                )
                            )
                        )
                    else:
                        parts.append(
                            choose(("на #", "#", "за #", "в #") if day not in DAYS[:2] else ("#", "на #"))
                        )
                if rng.random() < 0.68:
                    parts.append(choose(("у %", "группе %", "у группы %", "для %", "%", "%")))
                elif active and rng.random() < 0.62:
                    parts.append(choose(("у них", "им", "этой группе", "для них", "у ребят")))
                rng.shuffle(parts)
            if rng.random() < 0.6:
                parts.insert(0, choose(forms["prefix"]))
            if rng.random() < 0.41:
                parts.append(choose(forms["tail"]))
            text = " ".join(parts)
            text = text.replace("@acc", "{subject.acc}").replace("@", "{subject.dat}")
            text = text.replace("%", "{group}").replace("#", "{date}")
            binds = {
                "subject.acc": choose(pool["subject.acc"]),
                "subject.dat": choose(pool["subject.dat"]),
                "group": choose(pool["group"]),
                "date": day,
            }
            if not dev and rng.random() < 0.65:
                binds["group"] = choose(("ИБ-", "БИ-", "ТС-", "А-", str(rng.randint(1, 6)) + "/")) + str(
                    rng.randint(15, 899)
                )
            if mode == "pass":
                for name, value in binds.items():
                    text = text.replace("{" + name + "}", value)
            ex = annotate("free " + action + " " + text, binds)
            if not dev:
                ex = augment(ex, rng, choose((0, 0, 0, 1, 2, 3, 8)))
            if normalized(ex.text) not in exclude:
                break
        else:
            raise ValueError("no independent samples")
        sources = {}
        for name in FIELDS:
            use = active and (name != "subject" or mode == "carry") and not (live and name == "date")
            sources[name] = "set" if "B-" + name in ex.tags else "keep" if use else "reset"
        rows.append(Sample(hist, mode, ex, sources))
    return rows


def build(seed, size, validation):
    excluded = held_out()
    dev = samples(seed + 1, validation, excluded, True)
    excluded.update(normalized(r.example.text) for r in dev)
    return samples(seed, size, excluded), dev


def traces(seed, count, dev=False):
    rng = random.Random(seed)
    results = []
    for i in range(count):
        field = rng.choice(FIELDS)
        bit = 1 << FIELDS.index(field)
        length = rng.randint(6 if dev else 1, LIMIT)
        path, target = [], [0] * length
        root = rng.randrange(length)
        keep = i % 5 != 0
        block = i % 5 == 1 and root > 0
        correct = i % 5 == 2
        stop = rng.randrange(root) if block else -1
        for j in range(length):
            if j < root:
                flag = rng.choice((1, 2, 3)) if j == stop else 0
            elif j == root:
                flag = rng.choice((0, 1, 2, 3) if correct else (6, 7))
            else:
                flag = rng.choice((0, 1, 2, 3, 6, 7))
            if j == length - 1:
                flag &= ~1
            changed = rng.randrange(16) & ~bit if j + 1 < length else 0
            marked = rng.randrange(16) & ~bit
            path.append(
                changed
                | marked << 4
                | (marked & rng.randrange(16)) << 8
                | bit * ((flag & 1) + ((flag & 2) << 3) + ((flag & 4) << 6))
            )
        if keep:
            for j, v in enumerate(path):
                if v & (bit | bit << 4):
                    target[j] = int(bool(v & (bit << 8)))
                    break
        results.append((events(path, field, keep), target))
    return results
