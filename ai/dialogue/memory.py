import numpy as np

from ai.dialogue import LIMIT, MODES, Dialogue, encode
from ai.model import features, network
from ai.schema import QUESTIONS

RELATIONS = (*MODES, "repair", "recall")


def initialize(size, rng):
    params = network.initialize(size, rng, width=32, hidden=32, questions=True, actions=RELATIONS)
    params["pointer"] = rng.normal(0, 0.125, (64, len(QUESTIONS) + 1)).astype(np.float32)
    return params


def keys(histories):
    result = np.zeros((len(histories), LIMIT, len(QUESTIONS) + 1), dtype=np.float32)
    for i, history in enumerate(histories):
        seen = set()
        for j, topic in enumerate(history.topics):
            result[i, j, QUESTIONS.index(topic)] = 1
            result[i, j, -1] = topic not in seen
            seen.add(topic)
    return result


class Memory(Dialogue):
    modes = RELATIONS

    def predict(self, tokens, history):
        inputs = features.batch([encode(self.vocab, tokens, history)])
        scores, _ = network.forward(self.params, inputs, keys=keys([history]))
        turn = self.decode(tokens, scores[:3])
        if turn["relation"] == "recall":
            turn["reference"] = int(scores[3][0].argmax()) + 1
            turn["confidence"] = min(turn["confidence"], float(scores[3].max()))
        return turn


def resolve(base, turn, history, *, refinement=False):
    mode = turn["relation"]
    topic = turn["question"]
    slots = turn["actions"][0]["slots"]
    names = [s["name"] for s in slots]
    confidence = min(turn["confidence"], turn["question_confidence"])
    schedule = {"schedule", "next_lesson"}
    intents = {action["intent"] for action in base["actions"]}
    if mode == "pass":
        if turn["confidence"] >= 0.85 and intents <= schedule:
            return {**base, "confidence": 0.0}
        return base
    if mode == "recall":
        if (
            confidence < 0.7
            and base.get("relation")
            and min(base["confidence"], base["question_confidence"]) >= 0.9
        ):
            return base
        index = turn["reference"] - 1
        if (
            confidence < 0.7
            or not 0 <= index < len(history.topics)
            or history.topics[index] != topic
            or topic in history.topics[:index]
        ):
            return {
                **base,
                "actions": turn["actions"],
                "confidence": 0.0,
                "question": topic,
                "question_confidence": turn["question_confidence"],
                "relation": "",
            }
    if confidence < 0.7:
        return base
    if mode in ("new", "follow") and len(base["actions"]) > 1 and confidence < 0.9:
        return base
    override = refinement and confidence >= 0.93 and intents <= schedule | {"unknown"}
    if not override and base["confidence"] >= 0.9 and not intents <= schedule:
        if mode in ("new", "follow") or not intents <= {"unknown", "reminder", "change_group"}:
            return base
    if mode in ("carry", "own", "detail", "repair") and topic != history.last:
        return base
    if mode == "detail" and (not history.selected or slots):
        return base
    allowed = {"date", "group", "minutes"}
    if mode == "repair":
        if not allowed.intersection(names):
            return base
        allowed.add("scope")
    if len(set(names)) != len(names) or not set(names) <= allowed:
        return base
    if mode in ("new", "follow", "carry", "own", "detail"):
        if not override and base.get("relation") and base["confidence"] >= 0.85 and confidence < 0.95:
            return base
        if mode == "new" and not slots:
            return base
        if mode == "new" and confidence < 0.85 and not intents <= schedule:
            return base
        if mode in ("new", "follow") and confidence < 0.85 and base.get("question_confidence", 0) >= 0.9:
            return base
    return {**{k: v for k, v in base.items() if k != "reference"}, **turn}


def bind_replacement(turn, history):
    mode = turn["relation"]
    if mode not in ("carry", "repair", "own", "detail") or turn["confidence"] < 0.85:
        return turn
    action = turn["actions"][0]
    names = {slot["name"] for slot in action["slots"]}
    if mode in ("carry", "repair") and not names.intersection({"date", "group", "minutes"}):
        return turn
    if mode == "detail" and (not history.selected or names):
        return turn
    if "minutes" in names and history.last not in ("gaps", "lunch"):
        return turn
    intent = "next_lesson" if history.last in ("current", "next") else "schedule"
    return {
        **turn,
        "question": history.last,
        "question_confidence": turn["confidence"],
        "actions": [{**action, "intent": intent}],
    }


def recover(previous, turn, history):
    turn = bind_replacement(turn, history)
    mode = turn["relation"]
    if mode == "pass":
        return resolve(previous, turn, history)
    confidence = min(turn["question_confidence"], turn["confidence"])
    if confidence < 0.7:
        return previous
    intents = {action["intent"] for action in previous["actions"]}
    duration = (
        history.last in ("lunch", "gaps")
        and turn["question"] == history.last
        and mode in ("carry", "follow", "repair")
        and any(s["name"] == "minutes" for s in turn["actions"][0]["slots"])
    )
    if not intents <= {"schedule", "next_lesson", "unknown", "change_group", "reminder"}:
        if not (duration and previous["confidence"] < 0.7 and len(previous["actions"]) > 1):
            return previous
    if duration and mode == "follow" and previous["confidence"] < 0.7:
        turn = {**turn, "relation": "carry"}
    if mode == "recall" and previous.get("relation") == "recall":
        if previous["confidence"] > confidence:
            return previous
    if previous.get("relation") == "recall" and mode != "recall" and previous["confidence"] >= 0.9:
        return previous
    if previous.get("relation") and previous["confidence"] >= 0.7 and confidence < 0.9:
        return previous
    if mode == "detail" and not history.selected:
        return previous
    return resolve(previous, turn, history, refinement=True)
