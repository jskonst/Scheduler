from ai.dialogue import tracking
from ai.dialogue.origin.resolve import CHANGE, ERROR, available
from ai.dialogue.review.resolve import clarify
from ai.dialogue.selective import FIELD_WORDS, UNRELATED

EXCLUDED = (
    *UNRELATED,
    *ERROR,
    *CHANGE,
    "основн",
    "главн",
    "регист",
    "рассыл",
    "привяз",
    "экспорт",
    "пдф",
    "файл",
    "скача",
    "перевед",
    "добав",
    "отпис",
    "подпиш",
    "домаш",
    "контрольн",
    "прежн",
    "возвра",
    "верн",
    "повтор",
    "прошл",
    "назад",
    "изначал",
    "помн",
    "готовить",
    "перекус",
    "длительн",
    "сдавать",
    "курсов",
    "другую",
    "забудь",
    "поставь",
    "ведет",
)
SKIP = {
    "не",
    "нет",
    "или",
    "либо",
    "оба",
    "вместо",
    "сначала",
    "раньше",
    "неделю",
    "снова",
    "кто",
    "кабинет",
    "потом",
    "через",
    "вчера",
    "выше",
    "прошедший",
    "отмена",
    "поменять",
    "несколько",
    "вторую",
    "обед",
    "окно",
    "окна",
    "окон",
    "перерыв",
    "минут",
    "мин",
}
LEXICON = {
    "first": (
        "перв",
        "открыва",
        "начина",
        "начал",
        "старт",
        "ранн",
        "утра",
        "подойти",
        "приходи",
        "приход",
        "скольки",
    ),
    "last": (
        "последн",
        "крайн",
        "заканч",
        "конец",
        "финиш",
        "освобож",
        "домой",
        "свалив",
        "отпуст",
        "заверш",
        "уйти",
    ),
    "count": ("скольк", "скок", "сколк", "число", "количеств", "посчита", "много"),
    "day": ("пар", "занят", "лекци", "распис", "распа", "распу", "распе", "учеб", "распиш", "список"),
    "current": ("сейчас", "щас", "ща", "текущ", "идет", "данный"),
    "next": ("следующ", "ближайш", "дальше"),
}
DATE_WORDS = (
    "сегодня",
    "завтра",
    "послезавтра",
    "понедельник",
    "вторник",
    "среду",
    "среда",
    "четверг",
    "пятниц",
    "суббот",
    "воскресенье",
)


def trace(turn, history, auditor):
    if (
        not history
        or not history.path
        or history.last in ("next", "current")
        or turn["question"] in ("next", "current")
    ):
        return None
    positions = []
    for i, field in enumerate(tracking.FIELDS):
        if field == "group" and not history.group_active:
            continue
        if turn["tracking"][field] != "keep" or not any(v & (256 << i) for v in history.path):
            continue
        step, score = auditor.trace(history.path, field, True)
        if score >= 0.98 and available(history, field, step, "hint"):
            positions.append(dict(field=field, step=step, source="hint"))
    return positions[0] if len(positions) == 1 else None


def signal(topic, words):
    if topic == "first" and {"с", "какого", "часа"} <= words and "до" not in words:
        return True
    if topic not in LEXICON or not any(w.startswith(LEXICON[topic]) for w in words):
        return False
    if topic == "first" and "скольки" in words and "до" in words:
        return False
    if topic == "count" and words & {"во", "до", "со", "к"}:
        return False
    if topic == "current" and ("после" in words or any(w.startswith(LEXICON["next"]) for w in words)):
        return False
    if (
        topic in ("first", "last")
        and any(w.startswith("перв") for w in words)
        and any(w.startswith(("послед", "крайн")) for w in words)
    ):
        return False
    return True


def contradicts_return(prior, tokens):
    if prior.get("relation") != "carry" or prior.get("conflict") or not prior.get("tracking"):
        return False
    keys = [t.key for t in tokens]
    for field, op in prior["tracking"].items():
        if op not in ("back", "initial"):
            continue
        indices = [i for i, key in enumerate(keys) if key.startswith(FIELD_WORDS[field])]
        if len(indices) < 2:
            continue
        tail = keys[indices[-1] + 1 :]
        if (
            len(tail) >= 3
            and tail[0].startswith(("меня", "трог", "возвращ", "откат"))
            and tail[1:3] in (["не", "нужно"], ["не", "надо"], ["не", "стоит"])
        ):
            return True
    return False


def duration(prior, tokens):
    if prior.get("question") not in ("gaps", "lunch") or prior.get("tracking") or prior.get("relation"):
        return prior
    action = prior["actions"][0]
    if action["intent"] != "schedule" or any(s["name"] == "minutes" for s in action["slots"]):
        return prior
    for a, b, t in zip(tokens, tokens[1:], tokens[2:]):
        if (
            a.key not in ("мин", "минут")
            or b.key != "на"
            or not t.value.isdecimal()
            or not 1 <= int(t.value) <= 720
        ):
            continue
        slots = [
            (
                dict(s, name="minutes")
                if s["name"] == "date" and s["start"] == t.start and s["end"] == t.end
                else s
            )
            for s in action["slots"]
        ]
        if slots != action["slots"]:
            return dict(prior, actions=[dict(action, slots=slots)])
    return prior


def linked_return(prior, words, history):
    if (
        prior.get("transition") != "partial"
        or prior.get("relation") != "carry"
        or prior.get("reference")
        or prior.get("review")
        or not prior.get("tracking")
        or prior["actions"][0]["slots"]
        or not {"один", "шаг", "и"} <= words
        or not ({"назад", "откати", "верни"} & words)
        or words & {"не", "без", "оставь", "сохрани", "либо", "или", "кроме"}
    ):
        return None
    fields = dict(prior["tracking"])
    named = {k for k in tracking.FIELDS if any(w.startswith(FIELD_WORDS[k]) for w in words)}
    if len(named) < 2 or not any(fields[k] == "back" for k in named):
        return None
    for k in named:
        bit = 1 << tracking.FIELDS.index(k)
        if fields[k] not in ("keep", "back") or not any(change & bit for change in history.changes):
            return None
        fields[k] = "back"
    return dict(prior, tracking=fields)


def check_subject(prior, tokens, history, tracker):
    if (
        not tracker
        or not history
        or not history.subject_active
        or history.pending
        or prior.get("relation") != "recall"
        or prior.get("reference") != 1
        or prior.get("reliability", 1) >= 0.2
        or prior.get("review")
        or prior.get("conflict")
        or prior.get("question") != history.last
        or len(prior["actions"]) != 1
        or prior["actions"][0]["intent"] != "schedule"
        or prior["actions"][0]["slots"]
    ):
        return None
    words = {t.key for t in tokens}
    if (
        "по" not in words
        or words & {"не", "или", "либо", "раньше", "вместо"}
        or any(w.startswith(EXCLUDED) for w in words)
    ):
        return None
    turn = tracker.predict(tokens, history)
    if (
        turn["mode"] != "request"
        or turn["question"] != history.last
        or turn["confidence"] < 0.97
        or turn["question_confidence"] < 0.97
        or turn["tracking"] != dict(group="keep", date="keep", subject="set")
    ):
        return None
    slots = turn["actions"][0]["slots"]
    if not tracking.consistent(slots, turn["tracking"], tokens, tracker.vocab, []):
        return None
    if not any(a.key == "по" and b.start == slots[0]["start"] for a, b in zip(tokens, tokens[1:])):
        return None
    return dict(
        schema=prior["schema"],
        version=prior["version"],
        confidence=turn["confidence"],
        question=turn["question"],
        question_confidence=turn["question_confidence"],
        actions=turn["actions"],
        tracking=turn["tracking"],
        relation="follow",
    )


def resolve(prior, auditor, tokens, history, tracker=None):
    if history and not history.pending and contradicts_return(prior, tokens):
        return clarify(prior, tokens)
    corrected = check_subject(prior, tokens, history, tracker)
    if corrected:
        return corrected
    if (
        len(tokens) < 2
        or len(prior["actions"]) != 1
        or prior.get("conflict")
        or prior.get("review")
        or prior.get("reference")
        or prior.get("topic_reference")
        or prior.get("relation") in ("detail", "repair")
        or history
        and history.pending
    ):
        return prior
    before = prior["actions"][0]
    if before["intent"] not in ("schedule", "next_lesson", "unknown"):
        return prior
    words = {t.key for t in tokens}
    if history:
        linked = linked_return(prior, words, history)
        if linked:
            return linked
    if (
        prior.get("question") == "current"
        and before["intent"] == "next_lesson"
        and prior.get("relation") in (None, "new", "follow")
        and "не" not in words
        and any(
            a.key == "после" and b.key in ("текущей", "этой", "нынешней") for a, b in zip(tokens, tokens[1:])
        )
    ):
        return dict(prior, question="next")
    if prior.get("question") in ("gaps", "lunch"):
        return duration(prior, tokens)
    live_room = bool(words & {"сейчас", "щас"}) and before["intent"] in ("schedule", "next_lesson")
    if words & SKIP or any(
        w.startswith(EXCLUDED) and not (live_room and w.startswith("аудитор")) for w in words
    ):
        return prior
    if any(v not in ("keep", "set", "reset") for v in prior.get("tracking", {}).values()):
        return prior
    turn = auditor.predict(tokens, history)
    mode, topic, fields = turn["mode"], turn["question"], turn["tracking"]
    score = min(turn["question_confidence"], turn["confidence"])
    agreement = (
        history
        and history.path
        and prior.get("tracking") == fields
        and prior.get("relation") in ("carry", "follow")
        and prior.get("question") == topic
        and min(prior["confidence"], prior.get("question_confidence", 0)) >= 0.97
    )
    if mode == "pass" or score < (0.75 if agreement else 0.88) or not topic:
        return prior
    slots = turn["actions"][0]["slots"]
    if topic in ("current", "next") and fields["subject"] == "set":

        def generic(s):
            return s["name"] == "subject" and all(
                t.key in ("расписанию", "графику", "распе")
                for t in tokens
                if s["start"] <= t.start < s["end"]
            )

        slots[:] = [s for s in slots if not generic(s)]
        if not any(s["name"] == "subject" for s in slots):
            fields["subject"] = "reset"
    if not tracking.consistent(slots, fields, tokens, auditor.vocab, before["slots"]):
        return prior
    if mode == "carry":
        if not history or history.last in ("current", "next", "gaps", "lunch", "span") or not slots:
            return prior
    elif not signal(topic, words):
        return prior
    if not history and "keep" in fields.values():
        return prior
    if (
        words & {"моей", "мой", "нашу", "свою", "мне", "меня", "нас", "мои"}
        and history
        and history.group_active
    ):
        return prior
    if fields["subject"] == "keep" and history and not history.subject_active:
        fields["subject"] = "reset"
    if topic in ("current", "next") and (fields["subject"] != "reset" or fields["date"] != "reset"):
        return prior
    if any(w.startswith(DATE_WORDS) for w in words) and fields["date"] != "set":
        return prior
    if any(s["name"] == "group" for s in before["slots"]) and fields["group"] != "set":
        return prior
    if any(s["name"] not in tracking.FIELDS for s in before["slots"]):
        return prior
    for s in slots:
        if s["name"] == "date":
            span = [t for t in tokens if s["start"] <= t.start < s["end"]]
            if not any(t.key.startswith(DATE_WORDS) for t in span):
                return prior
            same = next(
                (
                    p
                    for p in before["slots"]
                    if p["name"] == "date"
                    and p["end"] == s["end"]
                    and p["start"] <= s["start"]
                    and p["start"] + 3 >= s["start"]
                ),
                None,
            )
            if same:
                s.update(same)
    repair = trace(turn, history, auditor)
    if score < 0.88:
        if repair and turn["tracking"] == prior.get("tracking") and before["slots"] == slots:
            return dict(prior, audit=repair)
        return prior
    if not repair:
        if mode == "carry":
            return prior
        if history:
            if history.subject_active and fields["subject"] != "set":
                return prior
            if (
                prior.get("relation") in ("own", "carry")
                or score < 0.94
                or fields["date"] != "set"
                and fields["subject"] != "set"
                and not words.intersection({"им", "они", "них", "ним", "ребятам"})
            ):
                return prior
            if prior.get("question") == topic and prior.get("confidence", 0) >= 0.9:
                return prior
        if before["intent"] == "unknown":
            if (
                not any(w.startswith(LEXICON["day"]) for w in words)
                or not slots
                and topic not in ("current", "next")
            ):
                return prior
        if prior.get("question") == topic and before["slots"] == slots and prior["confidence"] > 0.8:
            return prior
        if (
            prior.get("question") == "span"
            and topic != "current"
            and not (topic in ("first", "last") and not words.intersection({"и", "до", "от"}))
        ):
            return prior
    result = dict(
        schema=prior["schema"],
        version=prior["version"],
        confidence=turn["confidence"],
        question=topic,
        question_confidence=turn["question_confidence"],
        actions=turn["actions"],
        tracking=fields,
    )
    if history:
        result["relation"] = "carry" if mode == "carry" else "follow"
    if repair:
        result["audit"] = repair
    return result
