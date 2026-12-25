import random

from ai.dialogue import LIMIT, History
from ai.training.corpus import annotate, bank, normalized
from ai.training.dialogue.history.rollout import held_out
from ai.training.dialogue.replay.data import DAYS, SUBJECTS, State, Turn

TRAIN = SUBJECTS[:-4] + (
    ("теория чисел", "теории чисел", "теорию чисел", "теории чисел"),
    ("теоретическая механика", "теоретической механике", "теоретическую механику", "теоретической механики"),
    ("биология", "биологии", "биологию", "биологии"),
    ("бжд", "бжд", "бжд", "бжд"),
    ("математика", "математике", "математику", "математики"),
    ("математический анализ", "математическому анализу", "математический анализ", "математического анализа"),
    ("инженерная геодезия", "инженерной геодезии", "инженерную геодезию", "инженерной геодезии"),
    ("история России", "истории России", "историю России", "истории России"),
    (
        "теория и практика перевода",
        "теории и практике перевода",
        "теорию и практику перевода",
        "теории и практики перевода",
    ),
    (
        "алгоритмы и структуры данных",
        "алгоритмам и структурам данных",
        "алгоритмы и структуры данных",
        "алгоритмов и структур данных",
    ),
    (
        "языки программирования",
        "языкам программирования",
        "языки программирования",
        "языков программирования",
    ),
    (
        "история государства и права",
        "истории государства и права",
        "историю государства и права",
        "истории государства и права",
    ),
    (
        "основы теории управления",
        "основам теории управления",
        "основы теории управления",
        "основ теории управления",
    ),
    ("основы баз данных", "основам баз данных", "основы баз данных", "основ баз данных"),
    ("охрана труда", "охране труда", "охрану труда", "охраны труда"),
    (
        "физическая культура и спорт",
        "физической культуре и спорту",
        "физическую культуру и спорт",
        "физической культуры и спорта",
    ),
    ("экономика предприятия", "экономике предприятия", "экономику предприятия", "экономики предприятия"),
    (
        "теория машин и механизмов",
        "теории машин и механизмов",
        "теорию машин и механизмов",
        "теории машин и механизмов",
    ),
    ("электротехника", "электротехнике", "электротехнику", "электротехники"),
    ("англ", "англу", "англ", "англа"),
    ("геометрия", "геометрии", "геометрию", "геометрии"),
    ("матанализ", "матанализу", "матанализ", "матанализа"),
    ("инфа", "инфе", "инфу", "инфы"),
    (
        "физика и химия материалов",
        "физике и химии материалов",
        "физику и химию материалов",
        "физики и химии материалов",
    ),
    (
        "история и теория музыки",
        "истории и теории музыки",
        "историю и теорию музыки",
        "истории и теории музыки",
    ),
    (
        "проектирование и анализ алгоритмов",
        "проектированию и анализу алгоритмов",
        "проектирование и анализ алгоритмов",
        "проектирования и анализа алгоритмов",
    ),
    (
        "моделирование и анализ данных",
        "моделированию и анализу данных",
        "моделирование и анализ данных",
        "моделирования и анализа данных",
    ),
    (
        "статика и динамика твёрдых тел",
        "статике и динамике твёрдых тел",
        "статику и динамику твёрдых тел",
        "статики и динамики твёрдых тел",
    ),
    ("финансы и кредит", "финансам и кредиту", "финансы и кредит", "финансов и кредита"),
    (
        "история науки и техники",
        "истории науки и техники",
        "историю науки и техники",
        "истории науки и техники",
    ),
    ("иностранный язык", "иностранному языку", "иностранный язык", "иностранного языка"),
    (
        "основы работы с данными",
        "основам работы с данными",
        "основы работы с данными",
        "основ работы с данными",
    ),
    (
        "разработка и тестирование программ",
        "разработке и тестированию программ",
        "разработку и тестирование программ",
        "разработки и тестирования программ",
    ),
    ("техническая механика", "технической механике", "техническую механику", "технической механики"),
    (
        "дизайн и архитектура систем",
        "дизайну и архитектуре систем",
        "дизайн и архитектуру систем",
        "дизайна и архитектуры систем",
    ),
    ("физика твёрдого тела", "физике твёрдого тела", "физику твёрдого тела", "физики твёрдого тела"),
    ("право", "праву", "право", "права"),
    ("психология", "психологии", "психологию", "психологии"),
    ("биохимия", "биохимии", "биохимию", "биохимии"),
    ("социология", "социологии", "социологию", "социологии"),
)
VALID = SUBJECTS[-4:] + (
    ("теория информации", "теории информации", "теорию информации", "теории информации"),
    (
        "химия и физика полимеров",
        "химии и физике полимеров",
        "химию и физику полимеров",
        "химии и физики полимеров",
    ),
)
EXPLICIT = ("day", "day", "count", "count", "first", "last")
RETAIN = ("same", "same", "same_count", "same_day", "same_first", "same_last")


def route(rng):
    pick = rng.choice
    yield pick(EXPLICIT)
    for i in range(3):
        yield from (pick(RETAIN) for _ in range(rng.randint(2, 4)))
        if i == 1:
            yield "ask"
        if rng.random() < 0.55:
            yield pick(("all", "total"))
            yield pick(EXPLICIT)
        else:
            yield pick(("swap", "swap", *EXPLICIT))
    yield pick(RETAIN)
    yield "pass"


def make(rng, forms, names, op, old):
    pick = rng.choice
    new = pick([s for s in names if old.subject not in s])
    pattern = pick(forms[op])
    subject = ""
    if "@" in pattern:
        key, subject = next(
            (k, v) for k, v in zip(("@n", "@a", "@g", "@"), (new[0], new[2], new[3], new[1])) if k in pattern
        )
        pattern = pattern.replace(key, "{subject}")
    pattern = pattern.replace("%", old.subject or pick(names)[1])
    group = f"{rng.randint(1, 6)}/{rng.randint(100, 999)}"
    if rng.random() < 0.4:
        group = pick(("МИ", "АТ", "ВП", "КУ", "ГД", "СМ", "БН", "ФИ", "МС")) + "-" + str(rng.randint(10, 99))
    day = rng.randrange(len(DAYS))
    parts = [pattern]
    if op not in ("pass", "ask"):
        if not old.group or rng.random() < 0.45:
            parts.append(pick(("у {group}", "для {group}", "группе {group}", "у группы {group}", "{group}")))
        if not old.group or rng.random() < (0.75 if op.startswith("same") else 0.5):
            parts.append(pick(("на {date}", "за {date}", "в {date}") if day > 1 else ("на {date}", "{date}")))
        rng.shuffle(parts)
    if rng.random() < 0.68:
        parts.insert(0, pick(forms["prefix"]))
    if rng.random() < 0.65:
        parts.append(pick(forms["tail"]))
    text = " ".join(parts).replace(" ,", ",")
    if op in ("pass", "ask"):
        return Turn(annotate("free unknown " + text.replace("{subject}", subject)), op, {}, old)
    mode = "retain" if op.startswith("same") else "clear" if op in ("all", "total") else "change"
    topic = {"total": "count", "all": "day", "swap": old.topic, "same": old.topic}.get(
        op, op.removeprefix("same_")
    )
    if mode == "retain":
        subject = old.subject
    values = dict(subject=subject, date=DAYS[day], group=group)
    sample = annotate("free schedule." + topic + " " + text, values)
    fields = dict(
        subject={"retain": "keep", "change": "set", "clear": "reset"}[mode],
        group="set" if "{group}" in text else "keep",
        date="set" if "{date}" in text else "keep",
    )
    return Turn(
        sample,
        mode,
        fields,
        State(
            group if fields["group"] == "set" else old.group,
            day if fields["date"] == "set" else old.date,
            subject,
            topic,
        ),
    )


def chains(seed, count, exclude, forms, names):
    rng = random.Random(seed)
    result = []
    for _ in range(count):
        chain, state = [], State()
        for op in list(route(rng)):
            for _ in range(500):
                t = make(rng, forms, names, op, state)
                if normalized(t.example.text) not in exclude:
                    break
            else:
                raise ValueError(op)
            chain.append(t)
            state = t.expected
        result.append(chain)
    return result


def build(seed, size, validation):
    excluded = held_out()
    dev = chains(seed + 1, validation, excluded, bank("subjects/subjects_dev"), VALID)
    excluded.update(normalized(t.example.text) for c in dev for t in c)
    return chains(seed, size, excluded, bank("subjects/subjects"), TRAIN), dev


def examples(chains):
    for chain in chains:
        trail = []
        for t in chain:
            h = History()
            if trail:
                last = trail[0]
                topics = tuple(s.topic for s in trail)
                changes = tuple(
                    int(s.group != last.group)
                    + 2 * (s.date != last.date)
                    + 4 * bool(s.subject and s.subject != last.subject)
                    for s in trail
                )
                h = History(
                    last=last.topic,
                    previous=topics[1] if len(topics) > 1 else "",
                    topics=topics,
                    group_active=bool(last.group),
                    subject_active=bool(last.subject),
                    other_day=last.date != 0,
                    selected=last.topic in ("first", "last"),
                    changes=changes,
                )
            yield t.sample(h)
            if t.mode not in ("ask", "pass") and (not trail or trail[0] != t.expected):
                trail.insert(0, t.expected)
                del trail[LIMIT:]
