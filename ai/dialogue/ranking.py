import numpy as np

from ai.dialogue import LIMIT
from ai.dialogue.tracking import FIELDS, HEADS
from ai.dialogue.tracking import MODES as TRACKING_MODES
from ai.dialogue.tracking import SOURCES, Tracker, consistent
from ai.model import features, network
from ai.schema import QUESTIONS, TAGS, decode

MODES = (*TRACKING_MODES, "restore")
KEY_SIZE = 3 + 3 * len(QUESTIONS) + 3 * len(FIELDS)


def initialize(size, rng):
    params = network.initialize(
        size, rng, width=32, hidden=32, questions=True, actions=MODES, extra_heads=HEADS
    )
    params["pointer"] = rng.normal(0, 0.125, (64, KEY_SIZE)).astype(np.float32)
    return params


def keys(history):
    rows = np.zeros((LIMIT, KEY_SIZE), dtype=np.float32)
    if not history.topics:
        rows[0, 0] = 1
        return rows
    n = len(history.topics)
    rows[0, 0] = rows[n - 1, 1] = 1
    if n > 1:
        rows[1, 2] = 1
    for i, topic in enumerate(history.topics):
        start = 3 + 3 * QUESTIONS.index(topic)
        rows[i, start : start + 3] = (
            1,
            topic not in history.topics[:i],
            topic not in history.topics[i + 1 :],
        )
    for bit in range(len(FIELDS)):
        indices = [i for i, change in enumerate(history.changes) if change & (1 << bit)]
        if indices:
            start = 3 + 3 * (len(QUESTIONS) + bit)
            rows[indices, start] = 1
            rows[indices[0], start + 1] = rows[indices[-1], start + 2] = 1
    return rows


class Ranker(Tracker):
    def predict(self, tokens, history):
        inputs = features.batch([self.inputs(tokens, history)])
        heads, _ = network.forward(self.params, inputs, keys=keys(history)[None, :, :])
        action, tags, question = heads[:3]
        modes = action[:, 0].mean(axis=0)
        mode = MODES[int(modes.argmax())]
        track = {
            head[6:]: SOURCES[int(scores[0].argmax())]
            for head, scores in zip(sorted(HEADS), heads[3:-1], strict=True)
        }
        pointer = heads[-1][0]
        index = int(pointer.argmax())
        if mode == "restore":
            topic = history.topics[index]
        elif mode == "carry":
            topic = history.last
        else:
            topic = QUESTIONS[int(question[0].argmax())]
        intent = "next_lesson" if topic in ("current", "next") else "schedule"
        actions = decode(tokens, [intent] * len(tokens), [TAGS[i] for i in tags[:, 0].argmax(axis=1)])
        score = min(
            modes.max(), tags.max(axis=-1).min(), pointer.max(), *(scores.max() for scores in heads[3:-1])
        )
        return dict(
            actions=actions,
            tracking=track,
            question=topic,
            mode=mode,
            index=index,
            confidence=float(score),
            question_confidence=float(question.max() if mode == "request" else modes.max()),
        )


def resolve(previous, ranker, tokens, history):
    if not history or not history.topics or history.pending in ("date", "kind"):
        return previous
    if len(previous["actions"]) != 1 or previous.get("relation") in ("detail", "repair"):
        return previous
    base = previous["actions"][0]
    original = {s["name"] for s in base["slots"]}
    if base["intent"] not in ("schedule", "next_lesson", "unknown") or original - set(FIELDS):
        return previous
    words = {t.key for t in tokens}
    if words & {
        "либо",
        "или",
        "нет",
        "не",
        "отмени",
        "измени",
        "запиши",
        "добавь",
        "перенеси",
        "удали",
        "напоминай",
        "поставь",
        "подпиши",
        "реши",
        "сделай",
        "подготовь",
        "домашку",
        "задание",
        "курсовую",
        "контрольную",
        "преподает",
        "ведет",
        "аудиторию",
        "преподавателя",
        "настройки",
    }:
        return previous
    pred = ranker.predict(tokens, history)
    mode, topic, index = pred["mode"], pred["question"], pred["index"]
    score = min(pred["confidence"], pred["question_confidence"])
    if mode == "pass" or score < 0.76:
        return previous
    slots, fields = pred["actions"][0]["slots"], pred["tracking"]
    if not consistent(slots, fields, tokens, ranker.vocab, base["slots"]):
        return previous
    if any(fields[k] != "set" for k in original & {"group", "date"}):
        return previous
    titled = any(w.startswith(("предмет", "дисциплин")) for w in words)
    pronoun = titled or bool(words & {"ней", "нему", "нее", "она", "ее", "он", "него"})
    restore = mode == "restore"
    reference = any(
        w.startswith(
            (
                "верн",
                "напомн",
                "повтор",
                "изначаль",
                "первоначаль",
                "вспомн",
                "предыдущ",
                "раньш",
                "обратно",
                "опять",
                "назад",
                "прежн",
                "прошл",
                "начинал",
            )
        )
        for w in words
    )
    if restore:
        if (
            not index
            or slots
            or previous.get("conflict")
            or not (reference or words & {"диалога", "разговора", "самый"})
        ):
            return previous
        if previous.get("relation") == "recall" and previous.get("reference") != index + 1:
            explicit = words & {
                "изначально",
                "первоначальный",
                "ранний",
                "раннего",
                "переписки",
                "беседы",
                "предпоследний",
                "шаг",
            }
            beginning = words & {"начинали", "начали"} and words & {"чего", "откуда"}
            ordinal = words & {"первый", "первое", "первого"} and words & {
                "запрос",
                "ответ",
                "вопрос",
                "раз",
                "подсчет",
            }
            if not (explicit or ordinal or beginning):
                return previous
        fields = dict.fromkeys(FIELDS, "keep")
    elif "back" in fields.values():
        if not reference or not index or not history.changes:
            return previous
        for bit, field in enumerate(FIELDS):
            if fields[field] == "back" and not history.changes[index] & (1 << bit):
                return previous
    elif index or previous.get("relation") == "recall":
        return previous
    elif not history.subject_active and fields["subject"] != "set":
        if (
            score < 0.9
            or base["intent"] == "unknown"
            or not (history.group_active and fields["group"] == "keep" or fields["group"] == "set")
        ):
            return previous
        if not (
            words & {"них", "им", "они", "ребят", "ребятам", "аналогично", "столько", "там", "же"}
            or "group" in original
            and mode == "carry"
        ):
            return previous
        if previous.get("relation") in ("carry", "follow", "own") and previous.get("question") != topic:
            return previous
    if previous.get("conflict"):
        if previous["conflict"] not in ("ask_group", "check_group", "ask_date", "check_date"):
            return previous
        field = previous["conflict"].split("_")[1]
        if (
            len(base["slots"]) != 1
            or fields[field] != "set"
            or score < 0.86
            or not history.subject_active
            or not (pronoun or words & {"столько", "аналогично", "тоже", "все"})
        ):
            return previous
    if topic in ("gaps", "lunch"):
        if fields["subject"] in ("set", "back"):
            return previous
        fields["subject"] = "reset"
    if topic in ("current", "next"):
        if fields["date"] in ("set", "back"):
            return previous
        fields["date"] = "reset"
    if not restore and not history.subject_active and fields["subject"] == "keep":
        fields["subject"] = "reset"
    if history.subject_active and fields["subject"] == "set" and "subject" not in original:
        if words & {"этот", "эта", "эту", "этой", "этому", "тот", "ту"} and not words & {"по", "вместо"}:
            return previous
    if history.subject_active and pronoun and fields["subject"] == "reset" and topic not in ("gaps", "lunch"):
        if not words & {"без", "любой", "любые", "все", "всех", "всем", "разницы"}:
            fields["subject"] = "keep"
    result = dict(
        schema=previous["schema"],
        version=previous["version"],
        actions=pred["actions"],
        tracking=fields,
        question=topic,
        relation="follow" if mode == "request" else "carry",
        confidence=pred["confidence"],
        question_confidence=pred["question_confidence"],
    )
    if index:
        result["reference"] = index + 1
    return result
