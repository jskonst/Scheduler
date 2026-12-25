from ai.dialogue import History, tracking
from ai.dialogue.audit.resolve import DATE_WORDS
from ai.dialogue.review.resolve import clarify
from ai.dialogue.selective import UNRELATED

EXCLUDE = (
    *UNRELATED,
    "постав",
    "отмен",
    "сотри",
    "регистр",
    "отпиш",
    "подпиш",
    "файл",
    "скач",
    "экспорт",
    "добав",
    "напом",
    "ведет",
    "главн",
    "основн",
    "кабинет",
    "недел",
    "экзамен",
    "привяз",
    "подгрупп",
    "оповещ",
    "сохранить",
    "перепис",
    "рассыл",
    "парол",
)
TOTAL = ("все", "всех", "общ", "сумм", "фильтр", "ограничен", "вообще", "весь")
BROAD = (
    *TOTAL,
    "всю",
    "цел",
    "расп",
    "полн",
    "спис",
    "сброс",
    "без",
    "забудь",
    "сним",
    "убер",
    "всем",
    "разбора",
)
QUESTION = (
    "пар",
    "занят",
    "лекци",
    "распис",
    "распа",
    "распу",
    "предмет",
    "дисциплин",
    "спис",
    "учеб",
    "день",
)
REFERENCE = (
    "предыдущ",
    "раньш",
    "прежн",
    "начал",
    "прошл",
    "вернись",
    "откат",
    "возврат",
    "отмота",
    "изначал",
)
COUNT = ("скол", "скок", "счит", "посчит", "пересчит", "колич", "числ", "много")


def has(words, prefixes):
    return any(w.startswith(prefixes) for w in words)


def opening(prior, model, tokens, words):
    actions = prior["actions"]
    if (
        len(actions) != 1
        or actions[0]["intent"] != "schedule"
        or "по" not in words
        or prior.get("question_confidence", 0) >= 0.7
        or words & {"или", "либо", "не"}
        or {s["name"] for s in actions[0]["slots"]} != {"group", "date", "subject"}
    ):
        return prior
    mode, topic, _, out, score, q_score = model.predict(tokens, History())
    if (
        mode == "change"
        and score >= 0.9
        and q_score >= 0.95
        and topic == prior.get("question")
        and actions[0]["slots"] == out[0]["slots"]
    ):
        return dict(prior, question_confidence=q_score)
    return prior


def resolve(prior, model, tokens, history):
    if not history:
        return opening(prior, model, tokens, {t.key for t in tokens})
    if (
        history.pending
        or prior.get("audit")
        or prior.get("origin")
        or len(tokens) < 2
        or prior.get("conflict") not in (None, "ask_kind")
        or prior.get("relation") == "detail"
        or history.last in ("current", "next", "lunch", "gaps", "span")
    ):
        return prior
    words = {t.key for t in tokens}
    if has(words, EXCLUDE) or words & {
        "минут",
        "мин",
        "окно",
        "окна",
        "кто",
        "сейчас",
        "щас",
        "потом",
        "следующая",
    }:
        return prior
    actions = prior["actions"]
    uncertain = bool(words & {"или", "либо"}) or "ли" in words and "то" in words
    subject = has(words, ("предмет", "дисциплин", "фильтр", "ограничен"))
    reset = history.subject_active and (has(words, BROAD) and has(words, QUESTION) or subject)
    intents = {a["intent"] for a in actions}
    if not intents <= {"schedule", "unknown", "next_lesson"}:
        if not (
            reset
            and intents == {"daily_off", "schedule"}
            and "убери" in words
            and has(words, ("фильтр", "ограничен"))
            and not has(words, ("ежеднев", "утр", "кажд"))
        ):
            return prior
    if not (subject or uncertain or reset or words & {"по", "вместо", "про", "него", "ней", "нему", "виду"}):
        return prior
    mode, topic, fields, out, score, q_score = model.predict(tokens, history)
    if mode == "ask" and score >= 0.84:
        if not uncertain and (has(words, REFERENCE) or "назад" in words):
            return prior
        if prior.get("conflict") and not (subject or uncertain and "по" in words):
            return prior
        if not prior.get("review") and (
            subject or (uncertain and ("по" in words or has(words, ("групп", "дат"))))
        ):
            return clarify(prior, tokens)
        return prior
    if (
        prior.get("conflict")
        or mode == "pass"
        or score < 0.83
        or q_score < 0.78
        or topic not in ("day", "count", "first", "last")
        or uncertain
        or prior.get("review")
        or has(words, REFERENCE)
        or "назад" in words
        or words & {"самый", "первый"}
        and has(words, ("ответ", "вопрос", "запрос"))
    ):
        return prior
    if any(v not in ("keep", "set", "reset") for v in fields.values()):
        return prior
    slots = out[0]["slots"]
    named = {slot["name"] for slot in slots}
    if len(slots) != len(named) or not named <= set(tracking.FIELDS):
        return prior
    if any((v == "set") != (k in named) for k, v in fields.items()):
        return prior
    if any(s["name"] == "group" for a in actions for s in a["slots"]) and "group" not in named:
        return prior
    if has(words, DATE_WORDS) and "date" not in named:
        return prior
    if "date" not in named and has(words, ("пятничн", "субботн", "вторничн", "четвергов", "понедельничн")):
        return prior
    for slot in slots:
        part = [t for t in tokens if slot["start"] <= t.start < slot["end"]]
        if slot["name"] == "date" and (len(part) != 1 or not part[0].key.startswith(DATE_WORDS)):
            return prior
        if slot["name"] == "group" and (len(part) != 1 or "0" not in part[0].key):
            return prior
        if slot["name"] == "subject" and (
            not 1 <= len(part) <= 4 or any(not t.value.isalpha() for t in part)
        ):
            return prior
    if mode == "clear":
        if not reset or fields["subject"] != "reset" or topic not in ("day", "count"):
            return prior
        if (
            topic != history.last
            and prior.get("question") == history.last
            and prior.get("tracking", {}).get("subject") == "reset"
            and not has(words, (*COUNT, "спис", "расп", "покаж", "вывед", "дай", "цел", "день"))
        ):
            return prior
        if "не" in words and "только" not in words or words & {"оставь", "сохрани", "вернуть"}:
            return prior
        if "по" in words and not words.intersection(
            {"всем", "всех", "все", "предмету", "дисциплине", "парам", "итогу"}
        ):
            return prior
        if not has(words, BROAD) or (topic == "count" and not has(words, TOTAL)):
            return prior
    elif mode == "retain":
        if (
            not history.subject_active
            or fields["subject"] != "keep"
            or not words.intersection({"ней", "нему", "нему-то", "предмету", "дисциплине", "дисциплины"})
        ):
            return prior
        if topic == "count" and history.last != "count" and not has(words, COUNT):
            return prior
    elif mode == "change":
        if "subject" not in named or not words.intersection(
            {"по", "про", "вместо", "предмет", "дисциплину", "виду"}
        ):
            return prior
        if words & {"без", "забудь", "сними", "убери"} and "вместо" not in words:
            return prior
        if prior.get("relation") == "carry" and prior.get("confidence", 0) >= 0.95:
            previous = prior.get("tracking", {}).get("subject")
            if previous == "set" and prior.get("transition") == "repair":
                return prior
            if previous == "reset" and not history.subject_active and not subject:
                return prior
    else:
        return prior
    if "group" not in named and words & {"моей", "мое", "моих", "мой", "мою", "мои", "меня", "нас", "нашу"}:
        fields["group"] = "reset"
    if fields["group"] == "keep" and not history.group_active and words & {"них", "ним", "этой", "им", "они"}:
        return prior
    return dict(
        schema=prior["schema"],
        version=prior["version"],
        confidence=score,
        actions=out,
        question=topic,
        question_confidence=q_score,
        tracking=fields,
        relation="follow",
    )
