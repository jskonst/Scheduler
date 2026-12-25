from ai.dialogue import BREAKS, LIVE, Dialogue
from ai.dialogue.memory import RELATIONS
from ai.model import network

MODES = (*RELATIONS, "ask_group", "ask_date", "ask_minutes", "ask_kind")


def initialize(size, rng):
    return network.initialize(size, rng, width=32, hidden=32, questions=True, actions=MODES)


class Focus(Dialogue):
    modes = MODES

    def predict(self, tokens, history):
        return self.contextualize(super().predict(tokens, history), history)

    def contextualize(self, turn, history):
        mode = turn["relation"]
        if mode == "recall" and turn["question"] in history.topics:
            turn["reference"] = history.topics.index(turn["question"]) + 1
        if mode in ("carry", "own", "detail", "repair") or mode.startswith("ask_"):
            turn["question"] = history.last
            turn["question_confidence"] = turn["confidence"]
            turn["actions"][0]["intent"] = "next_lesson" if history.last in LIVE else "schedule"
        return turn


def resolve(previous, turn, tokens, history):
    mode = turn["relation"]
    if mode in ("new", "pass"):
        return previous
    actions = previous["actions"]
    intents = {a["intent"] for a in actions}
    if not intents <= {"schedule", "next_lesson", "unknown", "change_group", "reminder"}:
        return previous
    if intents & {"change_group", "reminder"} and previous["confidence"] >= 0.7:
        return previous
    slots = turn["actions"][0]["slots"]
    fields = {s["name"] for s in slots}
    if len(fields) != len(slots) or not fields <= {"date", "group", "minutes", "scope"}:
        return previous
    if "minutes" in fields and turn["question"] not in BREAKS:
        return previous
    if "date" in fields and turn["question"] in LIVE:
        return previous
    words = [token.key for token in tokens]
    choice = "или" in words or "либо" in words or words.count("то") >= 2 and words.count("ли") >= 2
    conflict = previous.get("conflict", "")
    score = min(turn["confidence"], turn["question_confidence"])
    if mode.startswith("ask_"):
        field = mode[4:]
        if (
            conflict
            and conflict != "ask_kind"
            or slots
            or score < 0.88
            or field == "minutes"
            and history.last not in BREAKS
            or field == "date"
            and history.last in LIVE
            or field == "kind"
            and not choice
            and previous.get("relation") == "recall"
        ):
            return previous
        if field != "kind" and (history.evidence or any("0" in word for word in words)):
            return previous
        return {
            **turn,
            "schema": previous["schema"],
            "version": previous["version"],
            "relation": "carry",
            "conflict": mode,
        }
    if mode == "repair" and "scope" not in fields and len(fields) == 1 and history.evidence:
        turn = {**turn, "relation": "carry"}
        mode = "carry"
    if choice or conflict or score < 0.82:
        return previous
    if mode == "recall":
        if previous.get("relation") == "recall" and previous["confidence"] > 0.9:
            return previous
        if not turn.get("reference") or slots or score < 0.86:
            return previous
    elif mode == "detail":
        if slots or not history.selected:
            return previous
    elif mode == "repair":
        if "scope" not in fields or len(fields) != 2:
            return previous
    elif mode == "carry":
        if len(fields) != 1 or "scope" in fields:
            return previous
        if "minutes" in fields and any(w.startswith(("обед", "столов", "перекус", "поес")) for w in words):
            return previous
    elif mode == "own":
        if "group" in fields or score < 0.93:
            return previous
    elif mode == "follow":
        if "scope" in fields or score < 0.92:
            return previous
        if intents == {"unknown"} and turn["question"] in LIVE:
            return previous
        if (
            previous.get("relation") in ("recall", "detail", "repair")
            or previous.get("question") == "span"
            and turn["question"] in {"first", "last"}
        ) and previous["confidence"] >= 0.7:
            return previous
        if turn["question"] == "day" and previous.get("question", "day") != "day" and score < 0.98:
            return previous
    proposed = {s["name"] for a in actions for s in a["slots"]}
    if mode not in ("repair", "detail") and proposed.intersection({"group", "date", "minutes"}) - fields:
        return previous
    if previous.get("relation") == mode and previous.get("question") == turn["question"]:
        if actions == turn["actions"]:
            return previous
        if mode == "carry" and previous.get("reliability", 0) >= 0.85 and proposed == fields:
            return previous
    return {"schema": previous["schema"], "version": previous["version"], **turn}
