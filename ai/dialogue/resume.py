from ai.dialogue.audit.resolve import DATE_WORDS
from ai.dialogue.opening import GROUP

RETURN = ("верн", "возвра", "повтор", "снова", "опять", "заново", "обратно", "вспомн", "напомн")
BLOCK = (
    "удал",
    "помен",
    "замен",
    "постав",
    "отмен",
    "добав",
    "напомин",
    "запиш",
    "включ",
    "выключ",
    "отключ",
    "основн",
    "подпис",
    "подпиш",
    "экспорт",
    "рассыл",
    "перенес",
)


def resolve(result, model, tokens, history):
    if (
        history.pending
        or history.evidence
        or result.get("conflict")
        or len(result["actions"]) != 1
        or result["actions"][0]["intent"] not in {"schedule", "unknown", "next_lesson"}
    ):
        return result
    words = [token.key for token in tokens]
    if not any(w.startswith(RETURN) for w in words) and "еще раз" not in " ".join(words):
        return result
    if any(w in {"или", "либо", "не", "нет"} or w.startswith(BLOCK) for w in words):
        return result
    action, kind, score, certainty = model.predict(tokens)
    if score < 0.8 or certainty < 0.9:
        return result
    groups = [t for t in tokens if GROUP.fullmatch(t.key)]
    days = [t for t in tokens if t.key.startswith(DATE_WORDS)]
    slots = {s["name"]: s for s in action["slots"]}
    answer = dict(
        schema=result["schema"],
        version=result["version"],
        actions=[action],
        question=kind,
        confidence=score,
        question_confidence=certainty,
    )
    if not slots:
        if groups or days or any("0" in w for w in words):
            return result
        if any(
            a.startswith(("последн", "перв")) and b.startswith(("вопрос", "запрос", "сообщен", "тем"))
            for a, b in zip(words, words[1:])
        ):
            return result
        past = any(
            w.startswith(("вопрос", "спраш", "запрос", "тем", "разговор", "обсужд", "говори")) for w in words
        ) or "было про" in " ".join(words)
        if not past or history.topics.count(kind) != 1 or kind == history.last:
            return result
        return dict(answer, relation="recall", reference=history.topics.index(kind) + 1)
    if (
        len(slots) != len(action["slots"])
        or set(slots) not in ({"date", "group", "subject"}, {"date", "group"})
        or len(groups) != 1
        or len(days) != 1
    ):
        return result
    if "subject" not in slots:
        current = result["actions"][0]
        if (
            any(s["name"] == "subject" for s in current["slots"])
            or any(w in {"по", "тому", "этой", "этому", "того", "нее", "нему"} for w in words)
            or result.get("question") != kind
            and result.get("confidence", 0.0) >= 0.7
        ):
            return result
    for name, token in (("group", groups[0]), ("date", days[0])):
        if not slots[name]["start"] <= token.start < slots[name]["end"]:
            return result
    return dict(answer, relation="new")
