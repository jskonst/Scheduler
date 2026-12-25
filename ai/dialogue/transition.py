from dataclasses import replace

from ai.dialogue import tracking
from ai.model import features, network
from ai.schema import QUESTIONS, TAGS, decode

MODES = ("pass", "carry", "request", "restore", "switch", "repair", "refine")
SELECTORS = ("current", "start", "previous", "recent", "earliest", *tracking.FIELDS)
HEADS = {**tracking.HEADS, "track_selector": SELECTORS}


def initialize(size, rng):
    return network.initialize(
        size, rng, width=32, hidden=32, questions=True, actions=MODES, extra_heads=HEADS
    )


def locate(history, selector, question):
    topics = history.topics
    if not topics:
        return None
    if selector == "current":
        return 0
    if selector == "start":
        return len(topics) - 1
    if selector == "previous":
        return 1 if len(topics) > 1 else None
    if selector in ("recent", "earliest"):
        if question not in topics:
            return None
        return (
            topics.index(question) if selector == "recent" else len(topics) - 1 - topics[::-1].index(question)
        )
    bit = 1 << tracking.FIELDS.index(selector)
    return next((i for i, mask in enumerate(history.changes) if mask & bit), None)


class Transition(tracking.Tracker):
    def inputs(self, tokens, h):
        local = replace(h, previous="", topics=(), changes=(), path=())
        return super().inputs(tokens, local)

    def predict(self, tokens, history):
        inputs = features.batch([self.inputs(tokens, history)])
        heads, _ = network.forward(self.params, inputs)
        action, tags, question = heads[:3]
        modes = action[:, 0].mean(axis=0)
        mode = MODES[int(modes.argmax())]
        values = {
            name[6:]: HEADS[name][int(score[0].argmax())]
            for name, score in zip(sorted(HEADS), heads[3:], strict=True)
        }
        selector = values.pop("selector")
        requested = QUESTIONS[int(question[0].argmax())]
        index = locate(history, selector, requested)
        if mode == "restore" and index is not None:
            topic = history.topics[index]
        elif mode in ("carry", "repair"):
            topic = history.last
        else:
            topic = requested
        intent = "next_lesson" if topic in ("current", "next") else "schedule"
        actions = decode(tokens, [intent] * len(tokens), [TAGS[i] for i in tags[:, 0].argmax(axis=1)])
        needs_topic = mode in ("switch", "request", "refine") or selector in ("recent", "earliest")
        score = min(modes.max(), tags.max(axis=-1).min(), *(s.max() for s in heads[3:]))
        return dict(
            actions=actions,
            tracking=values,
            mode=mode,
            selector=selector,
            index=index,
            question=topic,
            confidence=float(score),
            question_confidence=float(question.max() if needs_topic else modes.max()),
        )


def resolve(previous, model, tokens, history):
    if not history or not history.topics or history.pending in ("date", "kind"):
        return previous
    if len(previous["actions"]) != 1 or previous.get("conflict") or previous.get("relation") == "repair":
        return previous
    prior = previous["actions"][0]
    original = {s["name"] for s in prior["slots"]}
    if prior["intent"] not in ("schedule", "next_lesson", "unknown") or original - set(tracking.FIELDS):
        return previous
    words = {t.key for t in tokens}
    if words & {
        "либо",
        "или",
        "удали",
        "перенеси",
        "включи",
        "выключи",
        "отмени",
        "добавь",
        "поставь",
        "подпиши",
        "присылай",
        "напоминай",
        "запиши",
        "домашку",
        "задание",
        "аудиторию",
        "преподавателя",
        "настройки",
    }:
        return previous
    pred = model.predict(tokens, history)
    mode, selector, index = pred["mode"], pred["selector"], pred["index"]
    score = min(pred["confidence"], pred["question_confidence"])
    if mode == "pass" or index is None or score < 0.81:
        return previous
    topic, fields = pred["question"], pred["tracking"]
    slots = pred["actions"][0]["slots"]
    if not tracking.consistent(slots, fields, tokens, model.vocab, prior["slots"]):
        return previous
    if any(fields[k] != "set" for k in original & {"group", "date"}):
        return previous
    if history.subject_active and fields["subject"] == "set" and "subject" not in original:
        if words & {"этот", "эта", "эту", "этой", "этому", "тот", "ту"} and not words & {"по", "вместо"}:
            return previous
    recalled = previous.get("relation") == "recall" or previous.get("reference")
    named_start = words & {
        "началу",
        "начало",
        "началось",
        "начали",
        "начинали",
        "стартовали",
        "первое",
        "первый",
    }
    explicit = words & {
        "первый",
        "первого",
        "изначальный",
        "ранний",
        "раннего",
        "впервые",
        "первоначальный",
        "предпоследний",
        "шаг",
        "заново",
        "сначала",
        "другой",
        "новый",
    }
    if mode == "restore":
        if slots or selector not in ("start", "previous", "recent", "earliest"):
            return previous
        if recalled and previous.get("reference") != index + 1:
            if not (
                explicit
                or named_start
                and words & {"чего", "откуда", "разговор", "беседы", "диалога", "переписки"}
            ):
                return previous
        fields = dict.fromkeys(tracking.FIELDS, "keep")
    elif selector in tracking.FIELDS:
        if mode != "carry" or fields[selector] != "back" or list(fields.values()).count("back") != 1:
            return previous
    elif selector != "current" or "back" in fields.values():
        return previous
    elif previous.get("confidence") == 0 and not slots:
        return previous
    elif recalled and not (explicit or words & {"ошибка", "вместо", "забудь", "перепутал"}):
        return previous
    elif mode == "repair":
        if not slots or history.last in ("current", "next") or score < 0.86:
            return previous
        fields = {k: "set" if v == "set" else "keep" for k, v in fields.items()}
    elif mode == "refine":
        if score < 0.9 or slots:
            return previous
        if previous.get("question") != topic and (previous.get("reliability") or 0) >= 0.9:
            return previous
    elif mode == "switch":
        if score < 0.88 or not slots and not words & {"заново", "сначала", "другой", "новый", "забудь"}:
            return previous
        fields = {k: "set" if v == "set" else "reset" for k, v in fields.items()}
    else:
        if recalled or score < 0.9:
            return previous
        if not (history.subject_active or history.duration or fields["subject"] == "set"):
            return previous
        if history.duration and not history.subject_active and topic != history.last:
            if not (topic == "day" and words & {"расписание", "расписанию", "список", "целиком"}):
                return previous
        if mode == "carry" and not slots and not history.subject_active:
            return previous
    if topic in ("gaps", "lunch"):
        if fields["subject"] in ("set", "back"):
            return previous
        fields["subject"] = "reset"
    if topic in ("next", "current"):
        if fields["date"] in ("set", "back"):
            return previous
        fields["date"] = "reset"
    relation = "carry" if mode in ("carry", "repair", "restore") else "follow"
    result = dict(
        schema=previous["schema"],
        version=previous["version"],
        actions=pred["actions"],
        confidence=pred["confidence"],
        question=topic,
        question_confidence=pred["question_confidence"],
        tracking=fields,
        relation=relation,
        transition="partial" if selector in tracking.FIELDS else mode,
    )
    if index:
        result["reference"] = index + 1
    return result
