from ai.dialogue.audit.resolve import DATE_WORDS, LEXICON
from ai.dialogue.opening import GROUP, MARKERS, cue
from ai.dialogue.replay.resolve import has
from ai.dialogue.subjects.resolve import NONSCHEDULE, TOPICS, valid

EXCLUDED = (
    *NONSCHEDULE,
    "смени",
    "убер",
    "сними",
    "продолжительн",
    "длится",
    "препод",
    "ежеднев",
    "предыдущ",
    "повтор",
    "пришл",
    "следующ",
    "минут",
    "помен",
    "замен",
    "исправ",
    "сделай",
    "измен",
    "комнат",
)
OTHER = {
    "вчера",
    "либо",
    "или",
    "не",
    "без",
    "обед",
    "окно",
    "окна",
    "окон",
    "сейчас",
    "щас",
    "мин",
    "кто",
    "между",
    "нему",
    "ней",
    "ним",
    "тому",
    "этому",
    "этой",
    "тот",
    "опять",
    "часов",
    "csv",
    "ics",
    "pdf",
    "png",
    "json",
    "фильтра",
    "любой",
    "всем",
    "всех",
}
NON_SUBJECT = {
    "расписанию",
    "порядку",
    "итогу",
    "итогам",
    "плану",
    "времени",
    "очереди",
    "факту",
    "дням",
    "датам",
    "дате",
    "списку",
    "группе",
    "группам",
    "нему",
    "ней",
    "предметам",
    "этому",
    "этот",
    "графику",
    "парам",
    "занятиям",
    "прежнему",
    "подгруппам",
    "очередности",
    "аудиториям",
}


def feasible(tokens):
    words = {t.key for t in tokens}
    if not words.intersection(MARKERS) or words & OTHER or has(words, EXCLUDED):
        return False
    if sum(t.key == "по" for t in tokens) > 1:
        return False
    if any(left.key == "по" and right.key in NON_SUBJECT for left, right in zip(tokens, tokens[1:])):
        return False
    if not (
        has(words, DATE_WORDS)
        or any(GROUP.fullmatch(t.key) for t in tokens)
        or any(has(words, LEXICON[k]) for k in TOPICS)
    ):
        return False
    return True


def standalone(prior, tokens, history):
    if (
        history.pending
        or prior.get("conflict")
        or prior.get("audit")
        or prior.get("origin")
        or prior.get("recall")
        or prior.get("recovery")
    ):
        return False
    words = {t.key for t in tokens}
    return (
        words & {"теперь", "покажи", "найди", "проверь", "глянь", "подскажи"}
        and "по" in words
        and has(words, LEXICON["day"])
        and has(words, DATE_WORDS)
        and any(GROUP.fullmatch(t.key) for t in tokens)
        and not has(words, ("прошл", "верн", "прежн", "вспом", "изначал", "вместо", "назад"))
    )


def resolve(prior, branch, tokens, history=None):
    if history and not standalone(prior, tokens, history):
        return prior
    if prior.get("conflict") not in (None, "ask_kind") or prior.get("review") or not feasible(tokens):
        return prior
    action, topic, confidence, question_score = branch.predict(tokens)
    if confidence < 0.7 or question_score < 0.8 or topic not in TOPICS:
        return prior
    slots = action["slots"]
    fields = {name: "reset" for name in ("group", "date", "subject")}
    fields.update({s["name"]: "set" for s in slots})
    if fields["subject"] != "set" or not valid(slots, fields, tokens):
        return prior
    anchored = fields["date"] == fields["group"] == "set"
    if history and not anchored:
        return prior
    if confidence < 0.8 and (not anchored or prior["confidence"] >= 0.7):
        return prior
    subject = next(s for s in slots if s["name"] == "subject")
    index = next(i for i, t in enumerate(tokens) if t.start == subject["start"])
    if not index or tokens[index - 1].key not in MARKERS:
        return prior
    if history and prior["confidence"] >= 0.7:
        if len(prior["actions"]) != 1 or prior.get("question") != topic:
            return prior
        previous = prior["actions"][0]
        old = [s for s in previous["slots"] if s["name"] == "subject"]
        if (
            previous["intent"] != "schedule"
            or len(old) != 1
            or old[0]["start"] != subject["start"]
            or old[0]["end"] >= subject["end"]
            or any(s not in slots for s in previous["slots"] if s != old[0])
            or len(slots) != len(previous["slots"])
        ):
            return prior
        return dict(prior, actions=[action], confidence=min(confidence, prior["confidence"]))
    words = {t.key for t in tokens if not subject["start"] <= t.start < subject["end"]}
    evidence = has(words, LEXICON[topic]) or any(cue(w) == topic for w in words)
    if topic == "first" and has(words, ("начн",)):
        evidence = True
    if topic != "day" and not evidence:
        return prior
    intents = {a["intent"] for a in prior["actions"]}
    if not intents <= {"schedule", "unknown", "teacher", "note", "export", "next_lesson", "lesson_room"}:
        return prior
    if "lesson_room" in intents and (not anchored or "schedule" not in intents or prior["confidence"] >= 0.7):
        return prior
    if prior["confidence"] >= 0.7:
        if any(a["intent"] not in ("schedule", "unknown") for a in prior["actions"]):
            if confidence < 0.95 or not has(words, LEXICON["day"]):
                return prior
        if prior.get("question_confidence", 0) >= 0.9:
            old = prior.get("question")
            if old != topic and (topic == "day" or has(words, LEXICON.get(old, ())) and old != "day"):
                return prior
            if old == topic and action == prior["actions"][0] and not (anchored and "них" in words):
                return prior
        for previous in prior["actions"]:
            for slot in previous["slots"]:
                name = slot["name"]
                if name in ("group", "date") and fields[name] != "set":
                    return prior
                if name == "subject" and slot["start"] <= subject["start"] and slot["end"] >= subject["end"]:
                    if slot != subject and prior.get("question_confidence", 0) >= 0.9:
                        return prior
    return dict(
        schema=prior["schema"],
        version=prior["version"],
        confidence=confidence,
        question=topic,
        question_confidence=question_score,
        actions=[action],
        tracking=fields,
    )
