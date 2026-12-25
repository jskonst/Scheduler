from ai.dialogue import BREAKS, LIVE, Dialogue, encode, memory
from ai.model import features, network

FIELDS = ("date", "group", "minutes")
MODES = (
    "pass",
    "outside",
    "repair",
    "carry",
    "detail",
    "ask_kind",
    *(prefix + "_" + field for prefix in ("ask", "check", "agree") for field in FIELDS),
)


def initialize(size, rng):
    return network.initialize(size, rng, width=32, hidden=32, questions=True, actions=MODES)


CUES = {
    "choice": ("или", "либо"),
    "doubt": ("может", "кажется", "вроде", "наверное"),
    "negation": ("не", "нет"),
    "same": ("же", "прежн", "такая", "такое", "столько", "такой", "раньше"),
    "wrong": ("напут", "попут", "ошиб", "перепут", "друг", "неверн", "неправил", "иначе"),
    "date": ("дат", "день", "дня", "днем", "числ", "дне"),
    "group": ("групп", "номер"),
    "minutes": ("мин", "длител", "продолжител"),
    "details": ("препод", "вед", "кабинет", "аудитор", "провод"),
    "minimum": ("хотя", "минимум", "меньше", "короче"),
}


def cues(tokens):
    words = [token.key for token in tokens]
    for name, stems in CUES.items():
        if any(word.startswith(stems) for word in words):
            yield name
    if sum("0" in w and len(w) > 2 and not w.isdigit() for w in words) >= 2:
        yield "codes"


def refers_to_previous(tokens):
    words = [token.key for token in tokens]
    if any(w.startswith(("поправ", "исправ", "замени", "оговор", "вместо")) for w in words):
        return False
    same = {
        "тот",
        "ту",
        "та",
        "то",
        "те",
        "том",
        "той",
        "тех",
        "тем",
        "такая",
        "такое",
        "такой",
        "эту",
        "этот",
        "эта",
        "эти",
        "этих",
        "этой",
        "этом",
        "этим",
        "самый",
        "самое",
        "столько",
        "там",
        "тогда",
        "них",
        "нему",
        "ним",
        "ними",
        "нее",
        "него",
        "ней",
    }
    text = " ".join(words)
    return (
        any(w in same and following == "же" for w, following in zip(words, words[1:]))
        or any(
            w in ("раньше", "снова", "прошлый", "прежде")
            or w.startswith(("прежн", "остав", "повтор", "предыдущ"))
            for w in words
        )
        or any(
            phrase in text for phrase in ("как был", "без изменен", "не меня", "про котор", "где до этого")
        )
    )


def inputs(vocab, tokens, history):
    rows = encode(vocab, tokens, history)
    context = [vocab["fact:" + history.evidence]]
    context.extend(vocab["cue:" + name] for name in cues(tokens) if "cue:" + name in vocab)
    for row in rows:
        row.extend(context)
    return rows


class Clarifier(Dialogue):
    modes = MODES

    def predict(self, tokens, history):
        batch = features.batch([inputs(self.vocab, tokens, history)])
        scores, _ = network.forward(self.params, batch)
        turn = self.decode(tokens, scores)
        turn["certainty"] = float(scores[0][:, 0].mean(axis=0).max())
        return turn

    def resolve(self, base, tokens, history, prediction=None):
        turn = dict(prediction) if prediction is not None else self.predict(tokens, history)
        score = turn.pop("certainty")
        mode = turn["relation"]
        if mode == "pass" or score < 0.75:
            return base
        intents = {a["intent"] for a in base["actions"]}
        if mode == "outside":
            if score >= 0.92 and intents <= {"schedule", "next_lesson", "unknown"}:
                return {k: base[k] for k in ("schema", "version")} | {
                    "confidence": score,
                    "actions": [{**turn["actions"][0], "intent": "unknown", "slots": []}],
                }
            return base
        if mode in ("carry", "repair", "detail"):
            if turn["confidence"] < 0.86:
                return base
            return memory.recover(base, turn, history)
        prefix, field = mode.split("_")
        if field == "minutes" and history.last not in BREAKS or field == "date" and history.last in LIVE:
            return base
        if prefix != "ask" and (not history.evidence.endswith("_" + field) or not refers_to_previous(tokens)):
            return base
        if mode == "ask_kind" and base.get("relation") == "recall" and base["confidence"] > score:
            return base
        if base["confidence"] >= 0.85 and not intents <= {
            "unknown",
            "schedule",
            "next_lesson",
            "reminder",
            "change_group",
        }:
            return base
        action = turn["actions"][0]
        slots = [s for s in action["slots"] if s["name"] == field]
        if len(slots) > 2 or turn["confidence"] < 0.55:
            slots = []
        if prefix != "ask" and len(slots) != 1:
            return base
        intent = "next_lesson" if history.last in LIVE else "schedule"
        return {
            "schema": base["schema"],
            "version": base["version"],
            "question": history.last,
            "confidence": score,
            "question_confidence": score,
            "relation": "carry",
            "conflict": mode,
            "actions": [{**action, "intent": intent, "slots": slots}],
        }
