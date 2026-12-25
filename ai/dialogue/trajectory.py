from ai.dialogue import EVIDENCE, encode, focus
from ai.model import features, network
from ai.schema import QUESTIONS


def history_keys(history):
    yield "evidence:"
    for topic in dict.fromkeys(history.topics):
        index = history.topics.index(topic)
        yield f"trail:{topic}:{min(index, 4)}"


def extend_vocabulary(vocab):
    for name in [
        *("evidence:" + e for e in EVIDENCE),
        *(f"trail:{topic}:{i}" for topic in QUESTIONS for i in range(5)),
    ]:
        if name not in vocab:
            vocab[name] = len(vocab) + 1


class Trajectory(focus.Focus):
    def inputs(self, tokens, history):
        rows = encode(self.vocab, tokens, history)
        extra = [self.vocab[key] for key in history_keys(history)]
        for row in rows:
            row.extend(extra)
        return rows

    def predict(self, tokens, history):
        predictions, _ = network.forward(self.params, features.batch([self.inputs(tokens, history)]))
        return self.contextualize(self.decode(tokens, predictions), history)


def consensus(previous, turn, focused, tokens, history):
    if not focused or (focused["question"], focused["relation"]) != (turn["question"], turn["relation"]):
        return None
    mode, topic = focused["relation"], focused["question"]
    if (
        mode not in ("follow", "recall")
        or min(turn["question_confidence"], focused["question_confidence"]) < 0.95
    ):
        return None
    words = [token.key for token in tokens]
    if {"или", "либо", "не"} & set(words) or words.count("то") >= 2 and "ли" in words:
        return None
    action = previous["actions"][0]
    proposal = focused["actions"][0]
    slots = proposal["slots"]
    if mode == "recall" and not focused.get("reference"):
        return None
    if action["intent"] == "teacher" and not action["slots"]:
        if (
            slots
            or turn["actions"][0]["slots"]
            or topic not in ("first", "last")
            or min(focused["confidence"], turn["confidence"]) < 0.95
            or not any(w.startswith(("пар", "заняти", "лекци")) for w in words)
            or any(w.startswith(("препод", "вед", "читает", "кто", "кого")) for w in words)
        ):
            return None
    elif action["intent"] == "schedule" and not previous.get("relation"):
        if (
            previous.get("question") != topic
            or previous.get("question_confidence", 0) < 0.9
            or len(slots) != 1
            or slots[0]["name"] not in ("group", "date")
            or any(s["name"] != slots[0]["name"] for s in action["slots"])
            or len(action["slots"]) > 1
            or slots[0]["name"] == "date"
            and topic in ("current", "next")
        ):
            return None
        if mode == "recall":
            if (
                min(turn["confidence"], focused["confidence"]) < 0.7
                or focused["confidence"] < 0.9
                or proposal != turn["actions"][0]
                or not any(
                    w.startswith(("верн", "напомн", "повтор", "назад", "обратно", "снова")) for w in words
                )
            ):
                return None
        elif (
            topic != history.last
            or history.evidence not in ("other_date", "same_date")
            or focused["confidence"] < 0.82
            or action["slots"] != slots
            or "же" not in words
        ):
            return None
        else:
            focused = {**focused, "relation": "carry"}
    else:
        return None
    return {"schema": previous["schema"], "version": previous["version"], **focused}


def resolve(previous, turn, tokens, history, focused=None):
    if previous.get("conflict") or len(previous["actions"]) != 1:
        return previous
    action = previous["actions"][0]
    if agreed := consensus(previous, turn, focused, tokens, history):
        return agreed
    if action["intent"] not in ("schedule", "next_lesson", "unknown"):
        return previous
    if any(slot["name"] not in ("minutes", "scope", "group", "date") for slot in action["slots"]):
        return previous
    mode = turn["relation"]
    if mode.startswith("ask_") or mode in ("new", "pass"):
        return previous
    if min(turn["question_confidence"], turn["confidence"]) < 0.91:
        return previous
    if previous.get("relation") and previous["confidence"] > 0.92:
        return previous
    if mode == "recall" and not turn.get("reference"):
        return previous
    if (
        mode == "follow"
        and previous.get("question") != turn["question"]
        and turn["question_confidence"] < 0.97
    ):
        return previous
    return focus.resolve(previous, turn, tokens, history)
