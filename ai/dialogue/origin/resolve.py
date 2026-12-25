from ai.dialogue import selective
from ai.dialogue.origin import FIELDS
from ai.dialogue.review.resolve import clarify

ERROR = (
    "ошиб",
    "невер",
    "неправ",
    "спут",
    "пута",
    "перепут",
    "напут",
    "забыл",
    "пропуст",
    "сбил",
    "потерял",
    "сдвин",
    "подмен",
    "съех",
    "перескоч",
    "исправ",
    "поправ",
    "напортач",
)
CHANGE = ("помен", "измен", "сменил", "переключ", "заменил", "трогал", "сброс")
RECALL = ("указыв", "писал", "назыв", "сказал", "упоминал", "говорил", "просил", "запомн", "понял")
PAST = (
    "раньш",
    "сначала",
    "начал",
    "изначал",
    "реплик",
    "выше",
    "назад",
    "тогда",
    "истори",
    "сообщен",
    "давно",
    "сперва",
)
EXCLUDE = (
    *selective.UNRELATED,
    "основн",
    "главн",
    "регист",
    "рассыл",
    "привяз",
    "перевед",
    "выгруз",
    "отпиш",
    "поставь",
    "изменить",
    "перен",
    "поддерж",
    "файл",
    "пдф",
    "экспорт",
    "бота",
)


def available(history, field, step, source):
    bit = 1 << FIELDS.index(field)
    if not 1 <= step <= len(history.path) or any(v & (bit | bit << 4) for v in history.path[: step - 1]):
        return False
    event = history.path[step - 1]
    if source == "hint":
        return bool(event & bit << 8)
    if source == "before":
        return step < len(history.path) and event & bit != 0 and not event & bit << 4
    return source == "explicit" and (step == len(history.path) or event & (bit | bit << 4) != 0)


def weak_recall(previous, history, words):
    if (
        not history.group_active
        or not words.intersection({"им", "них", "ним", "они", "ними"})
        or previous.get("relation") != "recall"
        or previous.get("reliability", 1) >= 0.5
        or previous.get("question_confidence", 0) < 0.95
        or previous.get("question") not in ("first", "last", "count", "day")
        or previous.get("tracking")
        or previous.get("conflict")
        or len(previous["actions"]) != 1
        or previous["actions"][0]["intent"] != "schedule"
        or previous["actions"][0]["slots"]
        or words & {"не", "нет", "опять", "снова", "повтори", "про", "раз", "вспомни", "вернись"}
        or any(
            w.startswith(("прежн", "прошл", "предыдущ", "раньш", "обратн", "возвращ", "стар", "верн"))
            for w in words
        )
    ):
        return False
    index = previous.get("reference", 0) - 1
    return 0 < index < len(history.changes) and history.changes[index] & 1


def resolve(previous, locator, tokens, history):
    if not history or len(history.path) < 2 or history.pending or history.last in ("current", "next"):
        return None
    words = {t.key for t in tokens}
    if any(w.startswith(EXCLUDE) for w in words) or words & {
        "подпиши",
        "подпишись",
        "отмени",
        "удали",
        "запиши",
    }:
        return None
    past = any(w.startswith(PAST) for w in words)
    fault = any(w.startswith(ERROR) for w in words)
    actions = previous["actions"]
    ambiguous_group = (
        len(actions) == 1
        and actions[0]["intent"] == "change_group"
        and history.group_active
        and past
        and fault
        and "я" in words
        and previous.get("confidence", 1) < 0.9
        and not any(w.startswith(("смени", "помен", "установ", "замени", "выбер", "сохран")) for w in words)
        and [s["name"] for s in actions[0]["slots"]] == ["group"]
    )
    if not ambiguous_group and any(
        a["intent"] not in ("schedule", "next_lesson", "unknown") for a in actions
    ):
        return None
    if not fault and weak_recall(previous, history, words):
        result = dict(previous, relation="follow")
        del result["reference"]
        return result
    implicit = any(w.startswith(CHANGE) for w in words) and bool(
        words & {"ты", "сам", "сама", "зачем", "зря", "просил"}
    )
    contrast = "не" in words and ("а" in words or "за" in words or "на" in words) or "вместо" in words
    reported = any(w.startswith(RECALL) for w in words) and (past or bool(words & {"не", "другую", "другой"}))
    if not (fault or implicit or contrast or reported):
        return None
    if not past and not implicit and not contrast and "ты" not in words:
        return None
    mode, field, score, values = locator.predict(tokens, history)
    if ambiguous_group and (mode != "replace" or field != "group" or score < 0.98 or words & {"или", "либо"}):
        return None
    if mode == "pass" or score < 0.8:
        return None
    if mode == "doubt" or words & {"или", "либо"}:
        return clarify(previous, tokens) if fault and past else None
    if mode != "replace" and not any(w.startswith(selective.FIELD_WORDS[field]) for w in words):
        return None
    slots = []
    if mode == "replace":
        if not (past or fault or contrast) or len(values) != 1 or field == "topic":
            return None
        token, tag, strength = values[0]
        if tag != "B-" + field or strength < 0.7 or score < 0.9:
            return None
        if not past and not fault and not any(w.startswith(RECALL) for w in words):
            if (
                field == "date"
                and previous.get("relation") == "repair"
                and previous.get("question") == history.last
                and len(previous["actions"]) == 1
                and previous["actions"][0]["intent"] == "schedule"
            ):
                parts = previous["actions"][0]["slots"]
                if sorted(p["name"] for p in parts) == ["date", "group", "scope"] and any(
                    p["name"] == "date" and p["start"] <= token.start and token.end <= p["end"] for p in parts
                ):
                    return dict(previous, review="contrast")
            return None
        if field == "subject" and (not token.value.isalpha() or not history.subject_active):
            return None
        if field == "group" and not any(c.isdigit() for c in token.value):
            return None
        if any(s["name"] not in (field, "scope") for action in previous["actions"] for s in action["slots"]):
            return None
        slots.append(dict(name=field, start=token.start, end=token.end))
        if ambiguous_group and slots != actions[0]["slots"]:
            return None
    elif not (fault or reported or implicit):
        return None
    elif values or any(t.value.isdigit() or "/" in t.value for t in tokens):
        return None
    step, source, trust = locator.trace(history.path, field, mode)
    if (
        not step
        or trust < 0.85
        or not available(history, field, step, source)
        or (mode == "replace") != (source == "explicit")
        or (source == "before" and mode != "undo")
    ):
        if past and (fault or implicit) and not slots:
            return clarify(previous, tokens)
        return None
    if source == "before" and not implicit:
        return None
    return dict(
        schema=previous["schema"],
        version=previous["version"],
        confidence=min(trust, score),
        actions=[dict(intent="schedule", start=tokens[0].start, end=tokens[-1].end, slots=slots)],
        origin=dict(field=field, step=step, source=source),
    )
