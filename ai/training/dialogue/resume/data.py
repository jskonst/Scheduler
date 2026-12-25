import hashlib
import json
import random

from ai.training.corpus import (
    DATA,
    annotate,
    augment,
    evaluation_sets,
    family,
    held_dialogues,
    lines,
    normalized,
)

TOPICS = {
    "count": (
        "число занятий",
        "количестве пар",
        "сколько было пар",
        "подсчёт лекций",
        "количеству занятий",
        "сколько их было",
        "число пар",
        "подсчёт пар",
        "сколько всего занятий",
        "количество уроков",
    ),
    "first": (
        "начале занятий",
        "первой лекции",
        "началу дня",
        "когда на учёбу",
        "самую первую",
        "начало",
        "первой паре",
        "когда начинались занятия",
        "когда первая",
        "старт учёбы",
    ),
    "last": (
        "конце занятий",
        "последней лекции",
        "концу дня",
        "когда домой",
        "последнюю",
        "окончание пар",
        "последней паре",
        "когда заканчиваем",
        "когда последняя",
        "конец дня",
    ),
    "gaps": ("окнах", "перерывах", "промежутках", "окошках", "окна между парами", "свободные окна"),
    "span": ("длительности дня", "сколько времени учимся", "продолжительность дня", "длине учебного дня"),
    "day": ("расписание на день", "расписании целиком", "список пар", "план на день", "всех занятиях"),
}
LEADS = (
    "кстати повтори",
    "снова покажи",
    "напомни",
    "вернись к",
    "хочу вернуться к",
    "можешь вспомнить",
    "вернёмся к",
    "давай повторим",
    "а давай опять",
    "заново расскажи",
    "обратно к",
    "ещё разок",
)
LINKS = (
    "наш разговор о",
    "то что было про",
    "прошлый запрос про",
    "тему про",
    "что там было насчёт",
    "старому вопросу о",
    "предыдущий вопрос про",
    "к тому вопросу про",
    "как было с",
    "к разговору про",
)
PASS = (
    "не хочу больше обсуждать",
    "отмени",
    "не показывай",
    "ошибка в сообщении про",
    "сделай напоминание про",
    "хватит про",
    "внеси правку про",
    "запиши в заметки про",
    "убери из истории",
    "где мне поменять",
    "как отключить уведомления про",
)
SUFFIX = (
    "или расписание",
    "или нет",
    "и заодно смени группу",
    "а также выключи рассылку",
    "и отправь файлом",
    "но для другой группы",
    "или про время занятий",
    "а нет забудь",
)


def templates():
    for line in lines("train/dialogue/resume.txt"):
        if line.startswith("free schedule."):
            yield line
    for index, lead in enumerate(LEADS):
        for j, tail in enumerate(
            (
                "что будет первым занятием {date.day}",
                "со скольки начинается учёба {date.day}",
                "какая у них первая лекция {date.day}",
                "с какой пары они начинают {date.day}",
                "что у них {date.day} первым в расписании",
                "в какое время первая {date.day}",
                "какое занятие стоит первым {date.day}",
                "с чего учебный день начинается {date.day}",
                "что будет последней парой {date.day}",
                "до какого времени сидят {date.day}",
                "когда {date.day} отпустят домой",
                "чем они заканчивают {date.day}",
                "когда у них {date.day} конец пар",
                "последняя {date.day} во сколько",
                "сколько лекций за день {date.day}",
                "сколько {date.day} будет занятий",
                "посчитай суммарно пары {date.day}",
                "назови количество пар {date.day}",
                "открой весь день {date.day}",
                "покажи занятия {date.day} без фильтров",
                "распиши {date.day} все пары",
                "интересует учебный план на день {date.day}",
            )
        ):
            kind = "first" if j < 8 else "last" if j < 14 else "count" if j < 18 else "day"
            prefix = ("про", "к группе", "для", "у", "насчёт группы", "к")[(j + index) % 6]
            separator = (",", "!", ".", " —", ":", "?", "")[(j + index) % 7]
            end = ("", "?", " пожалуйста", "!", ".")[(index - j) % 5]
            yield f"free schedule.{kind} {lead} {prefix} {{group}}{separator} {tail}{end}"
    for lead in LEADS:
        for adjective in ("последний", "первый", "прошлый", "предыдущий"):
            for noun in ("вопрос", "запрос", "ответ", "разговор"):
                yield f"free unknown {lead} {adjective} {noun}"
    for kind, forms in TOPICS.items():
        for i, subject in enumerate(forms):
            for j, lead in enumerate(LEADS):
                link = LINKS[(i + j) % len(LINKS)]
                yield f"free schedule.{kind} {lead} {link} {subject}"
                yield f"free unknown {lead} {PASS[(i+j) % len(PASS)]} {subject}"
                yield f"free unknown {lead} про {subject} {SUFFIX[(i+j) % len(SUFFIX)]}"
    for lead in LEADS:
        for subject in (
            "мою запись",
            "файл",
            "настройки",
            "старую группу",
            "свою подписку",
            "пароль",
            "мой факультет",
            "сообщение",
            "преподавателя",
            "календарь",
            "домашку",
            "карточку",
        ):
            yield f"free unknown {lead} {subject}"


def build(seed):
    rng = random.Random(seed)
    values = json.loads((DATA / "values.json").read_text(encoding="utf-8"))
    values["group"] += ["ВТзд-44н", "53/112", "1/204", "ГмД-22", "АДЗ-33к", "МНв-16"]
    skip = {family(r) for rows in evaluation_sets().values() for _, r in rows}
    skip.update(family(r) for r in lines("dev.txt"))
    blocked = held_dialogues()
    train, dev = {}, {}
    for line in templates():
        key = family(line)
        if key in skip:
            continue
        target = dev if int(hashlib.sha256(key.encode()).hexdigest()[:4], 16) % 10 == 0 else train
        for i in range(12 if "{" in line else 5):
            item = annotate(line, {k: rng.choice(v) for k, v in values.items()})
            row = augment(item, rng, i)
            text = normalized(row.text)
            if text not in blocked:
                target[text] = row
    return [v for k, v in train.items() if k not in dev], list(dev.values())
