from ai.dialogue.audit.resolve import LEXICON
from ai.dialogue.opening.resolve import NON_SUBJECT
from ai.dialogue.replay.resolve import has
from ai.dialogue.review.resolve import clarify
from ai.dialogue.subjects.resolve import FILTER, NONSCHEDULE, TOPICS, valid

EXCLUDE = (
    *NONSCHEDULE,
    "измен",
    "исправ",
    "комнат",
    "парол",
    "перепис",
    "сменить",
    "заменить",
    "верни",
    "верну",
    "переключить",
    "назад",
    "изначал",
    "прошл",
    "исходн",
    "предыдущ",
    "отмот",
    "первонач",
    "ближайш",
    "следующ",
    "подробн",
    "текущ",
    "сдавать",
    "курсов",
    "обоих",
    "отключи",
)
SKIP = {
    "вчера",
    "кто",
    "между",
    "где",
    "окно",
    "окна",
    "окон",
    "сейчас",
    "щас",
    "минут",
    "мин",
    "часов",
    "меня",
    "мои",
    "моих",
    "моей",
    "pdf",
    "ics",
    "csv",
    "png",
    "json",
    "вторую",
}
REFERENCE = {"ней", "нему", "нему-то", "ней-то", "него", "нее", "нем"}
KEEP = {"же", "этим", "этот", "этой", "этому", "тот", "тем", "та", "той", "такой", "тот-то", "том"}
RESET = ("всех", "всем", "сброс", "убер", "убира", "сним", "без", "целиком", "общ", "сумм")
CUES = {
    "count": (*LEXICON["count"], "счита", "сосчит", "насчит", "подсчит"),
    "first": (*LEXICON["first"], "начн"),
    "last": (*LEXICON["last"], "закон", "кончит", "конец"),
    "day": (*LEXICON["day"], "весь", "целиком", "распис"),
}


def eligible(words):
    if has(words, EXCLUDE) or words & SKIP:
        return False
    if has(words, ("перв", "прошл", "последн")) and has(words, ("вопрос", "запрос", "сообщен", "ответ")):
        return False
    return bool(words & (REFERENCE | {"по", "про", "вместо"}) or has(words, FILTER))


NOT_TITLES = {
    "утро",
    "утра",
    "утренние",
    "день",
    "вечер",
    "окончание",
    "начало",
    "счету",
    "счет",
    "порядок",
    "время",
    "ужин",
    "завтрак",
    "количество",
    "очереди",
    "вопрос",
    "номер",
    "продолжительность",
}
PREPOSITIONS = {"в", "на", "к", "для", "с", "со", "по", "во", "о", "за", "у", "и", "или", "про", "до"}


def subject_marker(tokens, slot):
    before = [t.key for t in tokens if t.start < slot["start"]]
    if (
        not before
        or before[-1] not in {"по", "про", "интересует", "виду", "на"}
        and not before[-1].startswith(FILTER)
    ):
        return False
    part = [t.key for t in tokens if slot["start"] <= t.start < slot["end"]]
    return (
        part[0] not in NON_SUBJECT | REFERENCE | KEEP | NOT_TITLES | PREPOSITIONS
        and part[-1] not in PREPOSITIONS
        and not part[-1].startswith(("како", "получает", "начнет", "законч"))
    )


def expand_title(prior, opening, tokens):
    if (
        opening is None
        or prior.get("tracking", {}).get("subject") != "set"
        or len(prior["actions"]) != 1
        or prior.get("question") not in TOPICS
        or prior.get("conflict")
        or prior.get("reference")
    ):
        return prior
    old = prior["actions"][0]
    original = [s for s in old["slots"] if s["name"] == "subject"]
    if old["intent"] != "schedule" or len(original) != 1 or subject_marker(tokens, original[0]):
        return prior
    action, topic, confidence, confidence_question = opening.predict(tokens)
    if confidence < 0.9 or confidence_question < 0.9 or topic != prior["question"]:
        return prior
    if not valid(action["slots"], prior["tracking"], tokens):
        return prior
    if [s for s in old["slots"] if s["name"] != "subject"] != [
        s for s in action["slots"] if s["name"] != "subject"
    ]:
        return prior
    subject = next(s for s in action["slots"] if s["name"] == "subject")
    if (
        subject["end"] != original[0]["end"]
        or subject["start"] >= original[0]["start"]
        or not subject_marker(tokens, subject)
    ):
        return prior
    return dict(prior, actions=[action], confidence=min(prior["confidence"], confidence))


def topic_evidence(tokens, topic):
    for i, t in enumerate(tokens):
        if t.key == "чтобы" or t.key == "а" and i + 1 < len(tokens) and tokens[i + 1].key == "то":
            break
        if t.key.startswith(CUES[topic]):
            return True
    return False


def explicit_topic(tokens):
    words = {t.key for t in tokens}
    if words & {"не", "нет", "или", "либо", "кроме", "вместо", "без", "между", "после", "до", "перед"}:
        return None
    if has(words, ("вопрос", "запрос", "ответ", "вариант", "сообщен", "прошл", "верн", "повтор", "предыдущ")):
        return None
    first = bool(words & {"первая", "первую", "первое", "первым"})
    last = bool(
        words
        & {
            "последняя",
            "последнюю",
            "последнее",
            "последним",
            "заключительная",
            "заключительную",
            "заключительное",
            "завершающая",
            "финальная",
        }
    )
    count = bool(words & {"подсчитай", "посчитай", "количество", "число"}) or any(
        word.key == "сколько" and following.key in {"пар", "занятий", "лекций"}
        for word, following in zip(tokens, tokens[1:])
    )
    if first + last + count != 1:
        return None
    return "count" if count else "last" if last else "first"


def preserve_question(result, tokens, history, independent):
    if (
        not history
        or history.pending
        or result.get("question") != "day"
        or result["confidence"] < 0.7
        or result.get("relation") not in {"new", "follow"}
        or result.get("reference")
        or result.get("transition") in ("partial", "restore")
        or any(result.get(key) for key in ("audit", "review", "conflict", "origin", "recall", "recovery"))
        or len(result["actions"]) != 1
        or result["actions"][0]["intent"] != "schedule"
    ):
        return result
    topic = explicit_topic(tokens)
    if not topic:
        return result
    fresh = independent()
    if (
        fresh.get("question") != topic
        or fresh["question_confidence"] < 0.9
        or fresh["confidence"] < 0.7
        or len(fresh["actions"]) != 1
        or fresh["actions"][0]["intent"] != "schedule"
    ):
        return result
    return dict(result, question=topic, question_confidence=fresh["question_confidence"])


def resolve(prior, branch, tokens, history, opening=None):
    if (
        history.pending
        or history.last not in TOPICS
        or prior.get("origin")
        or prior.get("audit")
        or prior.get("review") not in (None, "clarify")
        or prior.get("relation") in ("detail", "repair")
        or prior.get("transition") in ("partial", "restore")
    ):
        return prior
    words = {t.key for t in tokens}
    if not eligible(words):
        return prior
    choices = bool(words & {"или", "либо"} or {"то", "ли"} <= words)
    filtered = has(words, FILTER)
    unclear = (
        choices
        or filtered
        and has(words, ("забыл", "вспомн", "уверен", "решил", "сомнева", "запута", "определил"))
    )
    if prior.get("conflict") not in (None, "ask_kind") and not unclear:
        return prior
    intents = {a["intent"] for a in prior["actions"]}
    if not intents <= {"schedule", "unknown", "note", "export", "next_lesson", "lesson_room", "teacher"}:
        return prior
    if intents & {"note", "lesson_room"} and prior["confidence"] >= 0.7:
        return prior
    mode, topic, fields, action, score = branch.predict(tokens, history)
    if unclear:
        alternatives = sum(t.key == "по" for t in tokens) >= 2 and choices
        if mode == "ask" and score >= 0.72 and (filtered or alternatives):
            return clarify(prior, tokens)
        return prior
    if prior.get("review") and not (mode == "retain" and score >= 0.96 and filtered and words & KEEP):
        return prior
    if prior.get("transition") == "repair" and not (
        mode == "retain" and score >= 0.95 and filtered and has(words, CUES.get(topic, ()))
    ):
        return prior
    if "по" in words and not filtered and not words & REFERENCE:
        expanded = expand_title(prior, opening, tokens)
        if expanded is not prior:
            return expanded
    if mode in ("ask", "pass") or topic not in TOPICS:
        return prior
    if score < 0.81:
        if (
            mode != "change"
            or opening is None
            or prior["confidence"] >= 0.7
            or score < 0.55
            or "по" not in words
            or fields["group"] != "set"
            or not topic_evidence(tokens, topic)
        ):
            return prior
        alternative, kind, prob, qprob = opening.predict(tokens)
        if action != alternative or topic != kind or prob < 0.72 or qprob < 0.9:
            return prior
        score = min(prob, qprob)
    if "не" in words and not (mode == "retain" and filtered and words & {"трогай", "меняй"}):
        return prior
    slots = action["slots"]
    if not valid(slots, fields, tokens) or any(fields[k] == "reset" for k in ("date", "group")):
        return prior
    if mode == "retain":
        if (
            fields["subject"] != "keep"
            or not history.subject_active
            or not (words & REFERENCE or filtered and (words & KEEP or has(words, ("остав", "прежн"))))
        ):
            return prior
        if has(words, RESET) and not words & REFERENCE and not words & {"тем", "этим", "той", "этому"}:
            return prior
    elif mode == "clear":
        if (
            not filtered
            or not has(words, RESET)
            or fields["subject"] != "reset"
            or topic not in ("day", "count")
        ):
            return prior
        if "по" in words and not words & {"всем", "всех", "дисциплине", "предмету", "итогу"}:
            return prior
    elif mode == "change":
        subject = next((s for s in slots if s["name"] == "subject"), None)
        if not subject or not subject_marker(tokens, subject):
            return prior
        old = [s for a in prior["actions"] for s in a["slots"] if s["name"] == "subject"]
        if prior["confidence"] >= 0.8 and any(
            s["end"] - s["start"] > subject["end"] - subject["start"] for s in old
        ):
            return prior
    if topic != history.last and not topic_evidence(tokens, topic):
        return prior
    if (
        topic == "day"
        and prior.get("question") in ("first", "last", "count")
        and prior.get("question_confidence", 0) >= 0.9
        and topic_evidence(tokens, prior["question"])
    ):
        return prior
    if prior.get("reference") and not (words & REFERENCE or filtered):
        if (
            mode != "change"
            or fields["group"] != "set"
            or score < 0.9
            or not topic_evidence(tokens, topic)
            or has(words, ("помн", "повтор", "раньш", "обратн", "вопрос", "ответ", "вспомн"))
        ):
            return prior
    if any(
        s["name"] in ("date", "group") and fields[s["name"]] != "set"
        for a in prior["actions"]
        for s in a["slots"]
    ):
        return prior
    return dict(
        schema=prior["schema"],
        version=prior["version"],
        question=topic,
        actions=[action],
        confidence=score,
        question_confidence=score,
        tracking=fields,
        relation="follow",
    )
