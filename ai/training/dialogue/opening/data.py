import random

from ai.training.catalog.data import EXTRA
from ai.training.corpus import annotate, bank, dataset, normalized
from ai.training.dialogue.history.rollout import held_out
from ai.training.dialogue.origin.data import DAYS
from ai.training.dialogue.subjects.data import TRAIN, VALID

COURSES = (
    TRAIN
    + EXTRA
    + (
        ("электроснабжение", "электроснабжению", "электроснабжение", "электроснабжения"),
        (
            "производственное оборудование",
            "производственному оборудованию",
            "производственное оборудование",
            "производственного оборудования",
        ),
        (
            "техническое регулирование и метрология",
            "техническому регулированию и метрологии",
            "техническое регулирование и метрология",
            "технического регулирования и метрологии",
        ),
        ("товароведение", "товароведению", "товароведение", "товароведения"),
        ("управление качеством", "управлению качеством", "управление качеством", "управления качеством"),
        (
            "аналитическая геометрия",
            "аналитической геометрии",
            "аналитическую геометрию",
            "аналитической геометрии",
        ),
        ("лингвистика", "лингвистике", "лингвистику", "лингвистики"),
        ("защита информации", "защите информации", "защиту информации", "защиты информации"),
        ("правовое обеспечение", "правовому обеспечению", "правовое обеспечение", "правового обеспечения"),
        ("компьютерное зрение", "компьютерному зрению", "компьютерное зрение", "компьютерного зрения"),
        (
            "программирование и анализ данных",
            "программированию и анализу данных",
            "программирование и анализ данных",
            "программирования и анализа данных",
        ),
        (
            "инженерные сети и системы",
            "инженерным сетям и системам",
            "инженерные сети и системы",
            "инженерных сетей и систем",
        ),
        (
            "проектирование баз данных",
            "проектированию баз данных",
            "проектирование баз данных",
            "проектирования баз данных",
        ),
        (
            "экономика и организация производства",
            "экономике и организации производства",
            "экономику и организацию производства",
            "экономики и организации производства",
        ),
        (
            "прикладное материаловедение",
            "прикладному материаловедению",
            "прикладное материаловедение",
            "прикладного материаловедения",
        ),
        ("микроконтроллеры", "микроконтроллерам", "микроконтроллеры", "микроконтроллеров"),
    )
)
KINDS = ("day", "day", "count", "count", "first", "last", "pass", "pass")
GROUPS = ("у {group}", "у группы {group}", "для {group}", "группе {group}", "для группы {group}", "{group}")


def insert(template, fragment, rng):
    words = template.split()
    positions = [0, len(words)] * 3
    for i, word in enumerate(words[:-1], 1):
        if word in (
            "глянь",
            "сколько",
            "покажи",
            "там",
            "что",
            "пары",
            "какие",
            "когда",
            "будет",
            "будут",
            "посчитай",
            "занятия",
            "лекции",
            "нужно",
            "много",
        ):
            positions.extend([i] * 2)
    words.insert(rng.choice(positions), fragment)
    return " ".join(words)


def variant(subject, rng):
    words = subject.split()
    positions = [i for i, word in enumerate(words) if len(word) >= 5]
    if positions:
        i = rng.choice(positions)
        value = words[i]
        j = rng.randrange(1, len(value) - 2)
        words[i] = value[:j] + value[j + 1] + value[j] + value[j + 2 :]
    return " ".join(words)


def draw(rng, templates, courses):
    topic = rng.choice(KINDS)
    phrase = rng.choice(templates[topic])
    forms = rng.choice(courses)
    subject = forms[1]
    for key, index in (("@n", 0), ("@a", 2), ("@g", 3)):
        if key in phrase:
            subject = forms[index]
            phrase = phrase.replace(key, "@")
    if rng.random() < 0.18:
        subject = variant(subject, rng)
    if topic == "pass":
        phrase = phrase.replace("%", rng.choice(courses)[1])
    phrase = phrase.replace("@", "{subject}")
    group = f"{rng.randint(1, 6)}/{rng.randint(100, 999)}"
    if rng.random() < 0.35:
        group = f"{rng.choice(('ПИ', 'КС', 'АРХ', 'МН', 'СА', 'УТ', 'ВС', 'ИВТ', 'СГ'))}-{rng.randint(10,99)}"
    day = rng.choice(DAYS)
    fragments = []
    if rng.random() < 0.79:
        fragments.append(rng.choice(GROUPS))
    if rng.random() < 0.88:
        fragments.append(
            rng.choice(
                ("{date}", "{date}", "на {date}")
                if day in ("сегодня", "завтра")
                else ("на {date}", "в {date}", "за {date}")
            )
        )
    rng.shuffle(fragments)
    for fragment in fragments:
        phrase = insert(phrase, fragment, rng)
    if rng.random() < 0.51:
        phrase = rng.choice(templates["prefix"]) + " " + phrase
    if rng.random() < 0.38:
        phrase += rng.choice((" ", ", ")) + rng.choice(templates["tail"])
    phrase += rng.choice(("", "", "", "?", "??", "!"))
    values = dict(subject=subject, group=group, date=day)
    if topic == "pass":
        return annotate("free unknown " + phrase, values)
    return annotate("free schedule." + topic + " " + phrase, values)


def generate(seed, count, exclude, dev=False):
    rng = random.Random(seed)
    templates = bank("planning/opening_dev" if dev else "planning/opening")
    rows = []
    for _ in range(count * 10):
        row = draw(rng, templates, VALID if dev else COURSES)
        key = normalized(row.text)
        if key in exclude:
            continue
        exclude.add(key)
        rows.append(row)
        if len(rows) == count:
            return rows
    raise ValueError("opening dataset exhausted")


def contrasts(seed, count, exclude):
    rng = random.Random(seed)
    queries = (
        ("day", "что у нас {date} по {subject}"),
        ("count", "сколько {date} занятий по {subject}"),
        ("day", "пары по {subject} {date}"),
        ("first", "первая пара {date} по {subject}"),
        ("last", "последняя лекция по {subject} {date}"),
        ("day", "какие будут {date} пары по {subject}"),
        ("count", "по {subject} {date} много ли занятий"),
        ("day", "{date} покажи расписание по {subject}"),
    )
    commands = (
        "запиши в заметки",
        "создай задание",
        "выгрузи файл",
        "напомни",
        "добавь задачу",
        "измени кабинет",
        "сохрани в календарь",
        "отмени",
        "поменяй время",
        "перенеси",
    )
    result = []
    for _ in range(count * 4):
        if len(result) >= count:
            break
        kind, question = rng.choice(queries)
        day = rng.choice(DAYS)
        if day not in ("сегодня", "завтра"):
            question = question.replace("{date}", "в {date}")
        values = dict(
            subject=rng.choice(COURSES)[1], date=day, group=f"{rng.randint(1,6)}/{rng.randint(100,999)}"
        )
        core = rng.choice(("у {group} ", "для группы {group} ", "{group}, ")) + question
        ask = rng.choice(
            ("проверь, ", "можно посмотреть, ", "глянь, ", "подскажи, ", "скажи пожалуйста, ", "")
        )
        prompt = rng.choice((ask + core, core.replace(question, ask + question)))
        command = rng.choice(commands)
        for label, phrase in (
            ("schedule." + kind, prompt),
            ("unknown", rng.choice((command + ", " + core, core + " и " + command))),
        ):
            row = annotate("free " + label + " " + phrase, values)
            key = normalized(row.text)
            if key not in exclude:
                result.append(row)
                exclude.add(key)
    if len(result) < count:
        raise ValueError("not enough contrast examples")
    return result[:count]


def standalone(seed, count, exclude):
    rng = random.Random(seed)
    requests = (
        ("day", "все занятия по {subject}"),
        ("day", "расписание пар по {subject}"),
        ("day", "лекции по {subject}"),
        ("day", "какие будут пары по {subject}"),
        ("count", "сколько пар по {subject} будет"),
        ("count", "число занятий по {subject}"),
        ("first", "во сколько стартует первая лекция по {subject}"),
        ("first", "когда начнутся занятия по {subject}"),
        ("last", "когда закончится последняя пара по {subject}"),
        ("last", "конец занятий по {subject}"),
    )
    result = []
    for _ in range(count * 5):
        if len(result) >= count:
            break
        kind, question = rng.choice(requests)
        group = rng.choice(
            (
                f"{rng.randint(1,6)}/{rng.randint(100,999)}",
                f"{rng.choice(('ПР', 'КН', 'СП', 'ФС', 'РТ'))}-{rng.randint(10,99)}",
            )
        )
        day = rng.choice(DAYS)
        parts = [rng.choice(GROUPS), "{date}" if day in ("сегодня", "завтра") else "в {date}", question]
        rng.shuffle(parts)
        prefix = rng.choice(("а ещё", "теперь", "а теперь", "давай теперь", "", "", "ещё вопрос", "и ещё"))
        ask = rng.choice(("покажи", "поищи", "найди", "проверь", "подскажи", "глянь", "", "можно узнать"))
        prompt = " ".join(filter(None, (prefix, ask, *parts)))
        row = annotate(
            "free schedule." + kind + " " + prompt,
            dict(group=group, date=day, subject=rng.choice(COURSES)[1]),
        )
        key = normalized(row.text)
        if key not in exclude:
            result.append(row)
            exclude.add(key)
    if len(result) < count:
        raise ValueError("not enough standalone requests")
    return result


def build(seed, size, validation):
    excluded = held_out()
    dev = generate(seed + 1, validation, excluded, True)
    train = generate(seed, size, excluded)
    train.extend(contrasts(seed + 2, size // 4, excluded))
    train.extend(standalone(seed + 3, size // 6, excluded))
    previous, _ = dataset(seed, 1)
    for row in previous:
        if row.context == "free" and "schedule" not in row.intents and normalized(row.text) not in excluded:
            train.append(annotate("free unknown " + row.text))
    return train, dev
