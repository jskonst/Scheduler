from ai.dialogue import History, tracking
from ai.dialogue.audit.resolve import DATE_WORDS, LEXICON
from ai.dialogue.replay.resolve import EXCLUDE, REFERENCE, has
from ai.dialogue.review.resolve import clarify

FILTER = ("дисциплин", "предмет", "фильтр")
NONSCHEDULE = (
    *EXCLUDE,
    "препод",
    "документ",
    "место",
    "помещен",
    "аудит",
    "запомина",
    "напиши",
    "рассыла",
    "звонок",
    "перен",
    "перерыв",
    "обед",
    "напом",
    "занеси",
    "внес",
    "привяж",
    "ежеднев",
    "длительн",
    "задал",
    "покин",
    "выгруз",
    "профиль",
    "будиль",
    "поддерж",
    "пауз",
)
PAST = (*REFERENCE, "исходн", "стартов", "первонач", "верни", "вернуть", "вспомн", "исток")
TOPICS = ("day", "count", "first", "last")
REFERENCE_WORDS = {"ней", "нему", "нему-то", "ней-то"}
NAMES = {"по", "про", "вместо", "виду", "интересует"}


def valid(slots, fields, tokens):
    spans = {s["name"]: s for s in slots}
    if len(spans) != len(slots) or not spans.keys() <= set(tracking.FIELDS):
        return False
    if any(v not in ("set", "reset", "keep") or (v == "set") != (k in spans) for k, v in fields.items()):
        return False
    for t in tokens:
        if t.key.startswith(DATE_WORDS) and spans.get("date", {}).get("start") != t.start:
            return False
        if "0" in t.key and spans.get("group", {}).get("start") != t.start:
            return False
    for name, s in spans.items():
        part = [t for t in tokens if s["start"] <= t.start < s["end"]]
        if name == "subject":
            if not 1 <= len(part) <= 6 or not all(t.value.replace("-", "").isalpha() for t in part):
                return False
            if part[0].key in {"по", "все", "ней", "нему", "этому", "этой", "той", "аналогии"}:
                return False
        elif len(part) != 1 or (name == "date" and not part[0].key.startswith(DATE_WORDS)):
            return False
        elif name == "group" and ("0" not in part[0].key or not any(c in part[0].key for c in "/-")):
            return False
    return True


def supported_subject(prior, slot, tokens, tracker):
    part = [t.key for t in tokens if slot["start"] <= t.start < slot["end"]]
    if not any(t.start < slot["start"] and (t.key in NAMES or t.key.startswith(FILTER)) for t in tokens):
        return False
    if prior.get("question_confidence", 0) < 0.9:
        return True
    if prior.get("question") in ("gaps", "lunch", "span"):
        return False
    existing = [s for a in prior["actions"] for s in a["slots"] if s["name"] == "subject"]
    if len(existing) == 1 and existing[0]["start"] < slot["start"] and existing[0]["end"] == slot["end"]:
        prefix = [t.key for t in tokens if existing[0]["start"] <= t.start < slot["start"]]
        if all("known:subject:" + word in tracker.vocab for word in prefix):
            return False
    if not existing and len(part) == 1:
        if "known:word:" + part[0] in tracker.vocab or has(
            part, ("числ", "колич", "занят", "расписан", "подсчет")
        ):
            return False
    return True


def resolve(prior, model, tokens, history, tracker):
    if (
        len(tokens) < 2
        or history
        and (history.pending or history.last not in TOPICS)
        or any(prior.get(k) for k in ("review", "audit", "origin", "reference", "topic_reference"))
        or prior.get("conflict") not in (None, "ask_kind")
        or prior.get("relation") in ("detail", "recall")
        or prior.get("transition") in ("partial", "restore", "repair")
    ):
        return prior
    words = {t.key for t in tokens}
    if has(words, ("перв", "прошл", "последн")) and has(words, ("вопрос", "запрос", "ответ", "сообщен")):
        return prior
    if (
        has(words, NONSCHEDULE)
        or has(words, PAST)
        or words
        & {"минут", "мин", "окно", "окна", "между", "кто", "где", "щас", "следующая", "назад", "вчера"}
    ):
        return prior
    filtered = has(words, FILTER)
    if not (filtered or words & (NAMES | REFERENCE_WORDS)):
        return prior
    intents = {a["intent"] for a in prior["actions"]}
    if not intents <= {"schedule", "unknown", "next_lesson", "lesson_room", "note"}:
        return prior
    possible_write = bool(intents & {"lesson_room", "note"})
    if possible_write and (
        not has(words, (*LEXICON["day"], *LEXICON["count"], *FILTER))
        or has(words, ("пиши", "заменить", "замет", "комнат", "запомн"))
    ):
        return prior
    mode, topic, fields, actions, score, qs = model.predict(tokens, history or History())
    uncertain = bool(words & {"или", "либо"}) or {"то", "ли"} <= words
    if (
        mode == "ask"
        and history
        and not possible_write
        and score >= 0.92
        and (filtered or uncertain and "по" in words)
    ):
        return clarify(prior, tokens)
    if (
        uncertain
        or mode not in ("change", "retain")
        or topic not in TOPICS
        or prior.get("conflict")
        or score < (0.92 if possible_write else 0.8)
        or qs < 0.76
    ):
        return prior
    slots = actions[0]["slots"]
    if not valid(slots, fields, tokens):
        return prior
    if any(s["name"] == "group" for a in prior["actions"] for s in a["slots"]) and fields["group"] != "set":
        return prior
    if mode == "retain":
        if not history or not history.subject_active or fields["subject"] != "keep":
            return prior
        if not (filtered or words & REFERENCE_WORDS) or words & {"без", "всем", "разные", "вместо"}:
            return prior
        if has(words, ("сним", "убер", "сброс", "отключ")) and "не" not in words:
            return prior
        if topic != history.last and not has(words, LEXICON[topic]):
            return prior
    else:
        if (
            fields["subject"] != "set"
            or not (filtered or words & NAMES)
            or words & {"без", "убери", "забудь"}
        ):
            return prior
        if not history and (not has(words, LEXICON[topic]) or not words & {"по", "про"}):
            return prior
        subject = next(s for s in slots if s["name"] == "subject")
        if not supported_subject(prior, subject, tokens, tracker):
            return prior
        if (
            prior.get("relation") == "carry"
            and prior.get("tracking", {}).get("subject") == "reset"
            and not filtered
        ):
            return prior
    result = dict(
        schema=prior["schema"],
        version=prior["version"],
        confidence=score,
        actions=actions,
        question=topic,
        question_confidence=qs,
    )
    if history:
        if fields["group"] == "keep" and words & {"меня", "нас", "мое", "мой", "моих", "мою", "мои", "моей"}:
            fields["group"] = "reset"
        result.update(tracking=fields, relation="follow")
    return result
