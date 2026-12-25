from dataclasses import replace

from ai.dialogue import selective, tracking
from ai.dialogue.review import KEYS, Plan, available, proposal, topic_index


def clarify(previous, tokens):
    return dict(
        schema=previous["schema"],
        version=previous["version"],
        confidence=1.0,
        review="clarify",
        actions=[dict(intent="schedule", start=tokens[0].start, end=tokens[-1].end, slots=[])],
    )


def recheck_date(previous, tokens, history, propose):
    if (
        not history
        or history.pending
        or not history.subject_active
        or history.evidence != "other_date"
        or previous.get("question") != history.last
        or previous.get("reliability", 1) >= 0.5
        or len(previous["actions"]) != 1
        or previous["actions"][0]["intent"] != "schedule"
        or previous["actions"][0]["slots"]
    ):
        return previous
    words = {t.key for t in tokens}
    if words & {
        "нет",
        "не",
        "или",
        "либо",
        "между",
        "вместо",
        "ли",
        "точно",
        "правда",
        "разве",
        "ведь",
        "почему",
    }:
        return previous
    candidate = propose(tokens, "free", replace(history, evidence=""))
    if (
        candidate.get("conflict")
        or candidate.get("question") != history.last
        or candidate.get("relation") != "follow"
        or min(candidate["confidence"], candidate.get("question_confidence", 0)) < 0.95
        or candidate.get("tracking") != dict(group="keep", date="set", subject="set")
        or len(candidate["actions"]) != 1
        or candidate["actions"][0]["intent"] != "schedule"
        or sorted(s["name"] for s in candidate["actions"][0]["slots"]) != ["date", "subject"]
    ):
        return previous
    return dict(candidate, review="recheck")


def protected(tokens):
    fixed = set(selective.protected_fields(tokens))
    for i, t in enumerate(tokens):
        if t.key != "без" or i + 1 >= len(tokens):
            continue
        start = i + 1
        if tokens[start].key.startswith(("смен", "изменен", "откат", "возврат", "замен")):
            start += 1
        if start < len(tokens):
            fixed.update(
                k for k, roots in selective.FIELD_WORDS.items() if tokens[start].key.startswith(roots)
            )
    for left, join, right in zip(tokens, tokens[1:], tokens[2:]):
        if join.key != "и":
            continue
        pair = {
            k
            for k, roots in selective.FIELD_WORDS.items()
            if left.key.startswith(roots) or right.key.startswith(roots)
        }
        if len(pair) == 2 and pair & fixed:
            fixed.update(pair)
    return fixed


def contradicts(tokens, fields):
    keys = [t.key for t in tokens]
    if len(fields) >= 2 and {"или", "либо"}.intersection(keys):
        return True
    for k in fields:
        positions = [i for i, word in enumerate(keys) if word.startswith(selective.FIELD_WORDS[k])]
        if not positions or positions[-1] - positions[0] < 2:
            continue
        prefix, suffix = keys[: positions[-1]], keys[positions[-1] + 1 :]
        if any(w.startswith(("верн", "возвра", "откат", "восстанов")) for w in prefix):
            if any(
                w == "не" and v.startswith(("меня", "трог", "возвращ", "откат"))
                for w, v in zip(suffix, suffix[1:])
            ):
                return True
    return False


def mixed_sources(current, plan):
    return (
        current.mode == "edit"
        and {"initial", "back"}.issubset(current.ops)
        and all(a == b or {a, b} == {"initial", "back"} for a, b in zip(current.ops, plan.ops, strict=True))
    )


def single_step(tokens):
    keys = [t.key for t in tokens]
    for i, word in enumerate(keys):
        if word != "назад":
            continue
        start = i
        if start and keys[start - 1] in ("шаг", "позицию", "ход"):
            start -= 1
        if start and keys[start - 1] in ("одну", "один"):
            start -= 1
        if 0 < start < i and keys[start - 1] == "на":
            return tokens[: start - 1] + tokens[i:]
    return tokens


def resolve(previous, reviewer, tokens, history):
    if (
        not history
        or not history.topics
        or history.pending
        or history.last in ("current", "next")
        or previous.get("relation") in ("detail", "repair")
        or not previous["actions"]
    ):
        return previous
    intents = {action["intent"] for action in previous["actions"]}
    if any(action["slots"] for action in previous["actions"]):
        return previous
    words = {token.key for token in tokens}
    if "0" in "".join(words) or any(w.startswith(selective.UNRELATED) for w in words):
        return previous
    fields = {k for k, roots in selective.FIELD_WORDS.items() if any(w.startswith(roots) for w in words)}
    if "ребят" in words:
        fields.add("group")
    fragmented = len(previous["actions"]) > 1
    if fragmented:
        if "unknown" not in intents or not intents <= {"schedule", "unknown", "note"} or len(fields) < 2:
            return previous
        if "note" in intents and not (words & {"тип", "смысл", "вид", "формат"} and "topic" in fields):
            return previous
    elif not intents <= {"schedule", "unknown", "next_lesson"}:
        return previous
    whole = (
        fields <= {"topic"}
        and words & {"целиком", "полностью", "весь", "самое", "все"}
        and any(w.startswith(("сообщен", "реплик", "ответ", "вопрос", "запрос")) for w in words)
    )
    if not (fields or whole) or not any(
        w.startswith((*selective.UNDO, "исход", "стартов", "сначала")) for w in words
    ):
        return previous
    if words & {"неделю", "неделе", "недели", "сегодня", "завтра", "вчера", "послезавтра", "профиль"}:
        return previous
    plan, confidence, verdict, trust = reviewer.predict(previous, tokens, history)
    if contradicts(tokens, fields) and previous.get("conflict") in (None, "", "ask_kind"):
        return clarify(previous, tokens)
    if previous.get("conflict"):
        return previous
    if fragmented and (plan.mode != "edit" or confidence < 0.95 or trust < 0.95 or verdict != "revise"):
        return previous
    fixed = protected(tokens)
    alternative = words & {"или", "либо"}
    if fixed and any(sum(t.key.startswith(selective.FIELD_WORDS[k]) for t in tokens) > 1 for k in fixed):
        if plan.mode == "ask" or verdict == "clarify":
            return clarify(previous, tokens)
    current = proposal(previous, history)
    if (
        current.mode == "previous"
        and not fixed
        and not alternative
        and len(fields) == 1
        and fields <= {"group", "subject"}
        and history.changes
        and len(history.changes) > 1
    ):
        field = next(iter(fields))
        shorter = single_step(tokens)
        if shorter != tokens and not history.changes[1] & (1 << KEYS.index(field)):
            step, score, label, certainty = reviewer.predict(previous, shorter, history)
            expected = Plan("edit", tuple("back" if k == field else "keep" for k in KEYS))
            if (
                step == expected
                and label == "revise"
                and min(score, certainty) >= 0.95
                and available(step, history)
            ):
                plan, confidence, verdict, trust = step, score, label, certainty
    fallback = previous
    if current.mode == "edit" and any(
        k in fixed and op != "keep" for k, op in zip(KEYS, current.ops, strict=True)
    ):
        fallback = clarify(previous, tokens)
    if verdict == "pass" or plan.mode == "pass":
        return fallback
    if plan.mode == "ask" or alternative:
        if verdict == "clarify" and confidence >= 0.75 and trust >= 0.75:
            return clarify(previous, tokens)
        return fallback
    if whole and plan.mode in ("start", "previous") and available(plan, history):
        if verdict == "accept" and current == plan:
            return dict(previous, review="accept") if previous.get("tracking") else previous
        if verdict != "revise" or confidence < 0.9 or trust < 0.9 or fixed:
            return fallback
        ref = len(history.topics) if plan.mode == "start" else 2
        topic = history.topics[ref - 1]
        if topic in ("current", "next"):
            return fallback
        ops = dict.fromkeys(tracking.FIELDS, "keep")
        if topic in ("gaps", "lunch"):
            ops["subject"] = "reset"
        return dict(
            schema=previous["schema"],
            version=previous["version"],
            confidence=confidence,
            question=topic,
            question_confidence=confidence,
            review="revise",
            reference=ref,
            actions=[dict(intent="schedule", start=tokens[0].start, end=tokens[-1].end, slots=[])],
            tracking=ops,
            transition="restore",
            relation="carry",
        )
    if plan.mode != "edit":
        return fallback
    if fixed and verdict == "accept" and current == plan and "без" in words:
        ops = tuple("keep" if k in fixed else op for k, op in zip(KEYS, plan.ops, strict=True))
        if ops != plan.ops:
            plan, verdict = Plan("edit", ops), "revise"
    changed = {k for k, op in zip(KEYS, plan.ops, strict=True) if op != "keep"}
    if not changed or not changed.issubset(fields):
        return fallback
    if "topic" in changed and not any(
        w.startswith(("тип", "смысл", "вид", "формат", "сут")) or w == "сам" for w in words
    ):
        return fallback
    if "date" in changed and words & {"пар", "занятий", "лекций", "продолжительность", "длительность"}:
        return fallback
    if changed & fixed:
        return fallback
    if not available(plan, history):
        return clarify(previous, tokens) if confidence >= 0.85 and verdict == "clarify" else fallback
    if verdict == "clarify" and trust >= 0.9:
        return clarify(previous, tokens)
    if verdict == "accept" and plan == current:
        return dict(previous, review="accept")
    if verdict != "revise" or confidence < 0.7 or trust < 0.76 or (confidence < 0.78 and trust < 0.92):
        return fallback
    if mixed_sources(current, plan) and available(current, history):
        return fallback
    ops = dict(zip(tracking.FIELDS, plan.ops[:3], strict=True))
    ref = topic_index(history, plan.ops[3]) if plan.ops[3] != "keep" else 0
    topic = history.topics[ref]
    if topic in ("current", "next"):
        return fallback
    if topic in ("gaps", "lunch"):
        if "subject" in changed:
            return clarify(previous, tokens)
        ops["subject"] = "reset"
    result = dict(
        schema=previous["schema"],
        version=previous["version"],
        confidence=confidence,
        question=topic,
        question_confidence=confidence,
        tracking=ops,
        review="revise",
        actions=[dict(intent="schedule", start=tokens[0].start, end=tokens[-1].end, slots=[])],
        transition="refine" if ref else "partial",
        relation="follow" if ref else "carry",
    )
    if ref:
        result["topic_reference"] = ref + 1
    return result
