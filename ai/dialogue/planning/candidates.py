from dataclasses import dataclass
from itertools import product

import numpy as np

from ai.dialogue import History
from ai.dialogue.opening import GROUP
from ai.dialogue.switching.resolve import (
    CUES,
    EXCLUDE,
    FILTER,
    KEEP,
    NON_SUBJECT,
    NOT_TITLES,
    PREPOSITIONS,
    REFERENCE,
    RESET,
    SKIP,
    TOPICS,
)

DAYS = set(
    (
        "сегодня завтра послезавтра понедельник вторник среда среду четверг пятница пятницу суббота субботу воскресенье "
        "пн вт ср чт пт сб вс понедельника вторника среды четверга пятницы субботы воскресенья "
        "понедельнику вторнику среде четвергу пятнице субботе воскресенью"
    ).split()
)
CHOICE = {"или", "либо"}
UNCERTAIN = (
    "забыл",
    "вспомн",
    "уверен",
    "решил",
    "сомнева",
    "запута",
    "определил",
    "помню",
    "путаю",
    "запамят",
)
LINKS = PREPOSITIONS | {"от", "из", "без", "и", "при", "под"}
SAME = KEEP | REFERENCE | {"так", "также", "аналогично", "аналогично-то", "такому", "таким", "тому"}
REQUEST = ("вопрос", "запрос", "повтор", "аналогич", "также", "ответ", "повтори", "столько")
TOPIC = {
    **CUES,
    "day": (*CUES["day"], "спис", "распоряд", "план", "урок"),
    "count": (*CUES["count"], "кол-во", "подсчет", "пересчит", "сосчит", "подсчит", "скока", "колич"),
    "first": (*CUES["first"], "раньш", "открыт"),
    "last": (*CUES["last"], "поздн", "отбой", "конца"),
}
BOUND = (
    "пожал",
    "дальш",
    "теперь",
    "тоже",
    "сейчас",
    "затем",
    "проверь",
    "точн",
    "подскаж",
    "подскажит",
    "покаж",
    "хочу",
    "нужно",
    "нужн",
    "интерес",
    "плиз",
    "вывед",
    "напомн",
    "групп",
    "получ",
    "скажи",
    "давай",
    "посмотр",
    "посмот",
    "глян",
    "смотр",
    "свер",
    "спасиб",
    "когда",
    "каки",
    "како",
    "начин",
    "будет",
    "будут",
    "надо",
    "сегодня",
    "мож",
    "потом",
    "повтор",
    "аналогич",
    "считай",
    "провер",
    "уточн",
    "попроб",
    "очень",
    "прям",
    "сроч",
    "так",
    "одно",
    "совс",
    "забыл",
    "стоит",
    "стоят",
    "выход",
    "было",
    "остал",
    "планиру",
    "помож",
    "намеч",
    "подска",
    "сравн",
    "много",
    "насчит",
    "скольк",
    "посчит",
)
STOP = {
    "мы",
    "мне",
    "там",
    "да",
    "ли",
    "же",
    "опять",
    "есть",
    "а",
    "но",
    "все",
    "что",
    "как",
    "тут",
    "уж",
    "вот",
    "них",
    "них-то",
    "нас",
    "им",
    "вам",
    "если",
    "ты",
    "меня",
    "меня-то",
    "ему",
    "он",
    "их",
    "ее",
    "нам",
    "еще",
    "ведь",
    "пока",
    "я",
    "чтоб",
    "чтобы",
    "хм",
    "щас",
    "ну",
    "бы",
    "были",
    "только",
    "потом",
    "ок",
}
BLOCKED = (
    NON_SUBJECT
    | NOT_TITLES
    | SAME
    | LINKS
    | STOP
    | {"всему", "всем", "всех", "всей", "всяким", "такой"}
    | {
        "поводу",
        "аналогии",
        "итогу",
        "нее",
        "мою",
        "моим",
        "моего",
        "моей",
        "тот",
        "наш",
        "нашу",
        "свою",
        "твою",
        "группу",
        "дням",
        "расписание",
        "расписанию",
        "количеству",
        "пары",
        "занятия",
        "сменам",
        "их",
        "такое",
    }
)
HOLD = (-1, -1)


@dataclass(frozen=True)
class Plan:
    mode: str
    topic: str = ""
    group: int | None = None
    date: int | None = None
    subject: tuple[int, int] | None = None


DEFER = Plan("pass")
ASK = Plan("ask")


def anchors(keys):
    return (
        [i for i, key in enumerate(keys) if GROUP.fullmatch(key)],
        [
            i
            for i, key in enumerate(keys)
            if key in DAYS and (key not in {"среды", "среде"} or i == 0 or keys[i - 1] in LINKS)
        ],
    )


def spans(keys, blocked):
    for start in range(1, len(keys)):
        before, key = keys[start - 1 : start + 1]
        if before not in {"по", "про"} or key.startswith(FILTER):
            continue
        if key in BLOCKED and not (before == "про" and key in NON_SUBJECT and key not in SAME):
            continue
        for i in range(start, min(start + 7, len(keys))):
            if i in blocked or not keys[i].replace("-", "").isalpha() or keys[i] in CHOICE:
                break
            if keys[i] not in LINKS:
                yield start, i + 1


def boundary(k):
    return k in STOP or k.startswith(BOUND) or any(k.startswith(t) for t in TOPIC.values())


def extent(keys, span, blocked):
    if not span or span == HOLD:
        return (False,) * 14
    left, right = span
    inside = keys[left:right]
    after = keys[right] if right < len(keys) else ""
    following = right + 1
    return (
        right == len(keys),
        right in blocked,
        after in LINKS,
        boundary(after),
        not after.isalpha(),
        after in LINKS and following in blocked,
        any(boundary(k) for k in inside),
        any(k in LINKS for k in inside),
        after in STOP,
        any(k in STOP for k in inside),
        after in SAME,
        inside[-1] in SAME,
        any(k in LINKS and k != "и" for k in inside),
        len(inside) > 1,
    )


def options(keys, history):
    groups, dates = anchors(keys)
    if len(groups) > 1 or len(dates) > 1 or keys.count("по") + keys.count("про") > 3:
        return (), None
    blocked = set(groups + dates)
    titles = list(spans(keys, blocked))
    subjects = [None, *titles]
    if history.subject_active:
        subjects.append(HOLD)
    words = set(keys)
    flags = (
        bool(groups),
        bool(dates),
        bool(titles),
        history.group_active,
        history.subject_active,
        history.other_day,
        bool(words & CHOICE or {"то", "ли"} <= words),
        any(k.startswith(UNCERTAIN) for k in words),
        bool(words & SAME),
        bool(words & REFERENCE),
        any(k.startswith(REQUEST) for k in words),
        any(k.startswith(FILTER) for k in words),
        any(k.startswith(RESET) for k in words),
        bool(words & SKIP or any(k.startswith(EXCLUDE) for k in words)),
        "не" in words,
        "все" in words,
        "же" in words,
        "так" in words,
        "как" in words,
        "без" in words,
        "во" in words,
        "когда" in words,
        bool(words & {"меняй", "трогай", "меняя", "оставь"}),
        any(k.startswith("показ") for k in words),
    )
    end = next(
        (i for i in range(len(keys) - 1) if keys[i] in {"чтоб", "чтобы"} or keys[i : i + 2] == ("а", "то")),
        len(keys),
    )
    cues = tuple(any(k.startswith(TOPIC[t]) for k in keys[:end]) for t in TOPICS)
    common = flags + cues + tuple(t == history.last for t in TOPICS)
    plans = [DEFER, ASK]
    rows = []
    for s in subjects:
        shape = extent(keys, s, blocked)
        for t, topic in enumerate(TOPICS):
            state = (
                s == HOLD,
                s is None,
                bool(s and s != HOLD),
                topic == history.last,
                cues[t],
                *(topic == kind for kind in TOPICS),
            )
            for g, d in product([*groups, None], [*dates, None]):
                plans.append(Plan("apply", topic, g, d, s))
                rows.append(
                    common
                    + (False, False)
                    + shape
                    + state
                    + (g is not None, d is not None, bool(groups and g is None), bool(dates and d is None))
                )
    padding = (False,) * (len(rows[0]) - len(common) - 2)
    rows[:0] = [common + (True, False) + padding, common + (False, True) + padding]
    return plans, np.asarray(rows, dtype=np.int8)


WIDTH = options(("по", "физике"), History())[1].shape[1]
