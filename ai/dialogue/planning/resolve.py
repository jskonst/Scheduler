from ai.dialogue import History
from ai.dialogue.planning.candidates import ASK, CHOICE, DEFER, HOLD, REQUEST, SAME, TOPIC, UNCERTAIN, anchors
from ai.dialogue.replay.resolve import has
from ai.dialogue.review.resolve import clarify
from ai.dialogue.switching.resolve import EXCLUDE, FILTER, REFERENCE, RESET, SKIP, TOPICS


def resolve(prior, planner, tokens, history):
    history = history or History()
    if (
        history.pending
        or history.last
        and history.last not in TOPICS
        or prior.get("origin")
        or prior.get("audit")
        or prior.get("review") not in (None, "clarify")
        or prior.get("transition") in ("partial", "restore")
        or prior.get("relation") in ("detail", "repair")
    ):
        return prior
    keys = tuple(t.key for t in tokens)
    words = set(keys)
    filtered = has(words, FILTER)
    if "вместо" in words or not (filtered or words & (REFERENCE | {"по", "про"})):
        return prior
    personal = any(
        k == "меня"
        and (
            i + 1 == len(keys) or not keys[i + 1].startswith("интересу") or i and keys[i - 1] in {"у", "для"}
        )
        for i, k in enumerate(keys)
    )
    if (
        personal
        or words & (SKIP - {"меня"})
        or has(words, EXCLUDE)
        or has(
            words,
            ("поменя", "сделай", "куратор", "деканат", "ошиб", "перепут", "свою", "мою", "обратн", "откат"),
        )
    ):
        return prior
    intents = {a["intent"] for a in prior["actions"]}
    if not intents <= {"schedule", "unknown", "note", "export", "next_lesson", "lesson_room", "teacher"}:
        return prior

    choice = bool(words & CHOICE or {"то", "ли"} <= words)
    unsure = filtered and has(words, UNCERTAIN)
    same_question = has(words, REQUEST) or any(
        keys[i : i + 2] == ("так", "же") or keys[i : i + 3] == ("то", "же", "самое") for i in range(len(keys))
    )
    groups, dates = anchors(keys)
    if any("0" in k and i not in groups for i, k in enumerate(keys)):
        return prior
    if len(groups) > 1 or len(dates) > 1:
        return prior
    if not history.last and not (groups and dates and "по" in words):
        return prior
    plan, score, margin = planner.choose(keys, history)
    if not plan or plan == DEFER or score < 0.76 or margin < 0.60:
        return prior
    if plan == ASK:
        if history.last and (unsure or choice and keys.count("по") + keys.count("про") >= 2):
            return clarify(prior, tokens)
        return prior
    if (intents - {"schedule", "unknown"}) and prior["confidence"] >= 0.7:
        return prior
    if choice or unsure or "не" in words and not words & {"меняй", "трогай", "меняя"}:
        return prior
    if prior.get("conflict") not in (None, "ask_kind"):
        if (
            prior["conflict"] not in ("ask_date", "check_date")
            or not dates
            or not same_question
            or score < 0.9
            or words & {"нет", "разве", "ведь", "почему", "вместо"}
        ):
            return prior
    if bool(groups) != (plan.group is not None) or bool(dates) != (plan.date is not None):
        return prior
    if plan.subject == HOLD:
        if "по" in words and not words & (REFERENCE | SAME):
            return prior
        if not (
            history.subject_active
            and (
                words & REFERENCE
                or filtered
                and (words & SAME or has(words, ("остав", "прежн", "меняй", "трогай")))
            )
        ):
            return prior
    elif plan.subject is None:
        if not filtered or not has(words, RESET) or plan.topic not in ("day", "count"):
            return prior
        if plan.topic != history.last and not has(words, TOPIC[plan.topic]):
            return prior
    elif not (groups or dates or same_question):
        return prior
    elif plan.subject[1] - plan.subject[0] > 1:
        last = keys[plan.subject[1] - 1]
        if last.startswith(("можешь", "помож", "подскаж", "покаж", "пожал", "скажи")) or last in SAME:
            return prior
    if prior.get("reference") and not (same_question or words & REFERENCE or filtered):
        return prior
    if prior.get("review") and score < 0.95:
        return prior
    spans = {}
    for key in ("group", "date"):
        index = getattr(plan, key)
        if index is not None:
            spans[key] = (index, index + 1)
    if plan.subject and plan.subject != HOLD:
        spans["subject"] = plan.subject
    fields = {k: "set" if k in spans else "keep" for k in ("group", "date", "subject")}
    if plan.subject is None:
        fields["subject"] = "reset"
    slots = [
        dict(name=name, start=tokens[i].start, end=tokens[j - 1].end)
        for name, (i, j) in sorted(spans.items(), key=lambda item: item[1])
    ]
    action = dict(intent="schedule", start=tokens[0].start, end=tokens[-1].end, slots=slots)
    result = dict(
        schema=prior["schema"],
        version=prior["version"],
        question=plan.topic,
        confidence=score,
        question_confidence=score,
        actions=[action],
        tracking=fields,
    )
    if history.last:
        result["relation"] = "follow"
    return result
