from collections import Counter

import numpy as np

from ai.dialogue import BREAKS, LIVE, doubts
from ai.model.network import softmax

LABELS = ("direct", "outside", "date", "group", "minutes", "kind")
READ = {"schedule", "next_lesson"}


def initialize(size, rng):
    return {
        "input": rng.normal(0, 0.055, (size, 48)).astype(np.float32),
        "bias": np.zeros(48, np.float32),
        "output": rng.normal(0, 0.14, (48, len(LABELS) + 1)).astype(np.float32),
        "offset": np.zeros(len(LABELS) + 1, np.float32),
        "scale": np.array([1.0, 0.0, 0.45, 0.8], np.float32),
    }


def sigmoid(x):
    return 1 / (1 + np.exp(-np.clip(x, -35, 35)))


def logit_input(p):
    return float(-np.log10(max(1.0e-6, 1 - p))) / 3


def signals(proposal, tokens, history, trace):
    words = [token.key for token in tokens]
    x = {
        "length": min(1.0, len(tokens) / 16),
        "depth": len(history.topics) / 15,
        "selected": int(history.selected),
        "duration": int(history.duration),
        "last:" + history.last: 1,
        "pending:" + history.pending: 1,
        "evidence:" + history.evidence: 1,
        "conflict:" + proposal.get("conflict", ""): 1,
    }
    for cue in doubts.cues(tokens):
        x["cue:" + cue] = 1
    for word in words:
        x["word:" + word] = 1
        if len(word) >= 5:
            x["stem:" + word[:4]] = 1
    for left, right in zip(words, words[1:]):
        x["pair:" + left + " " + right] = 1
    focus = proposal.get("question", "")
    values = [(s["name"], s["start"], s["end"]) for a in proposal["actions"] for s in a["slots"]]
    for i, stage in enumerate((proposal, *trace)):
        prefix = str(i) + ":"
        q = stage.get("question", "")
        relation = stage.get("relation", "")
        x[prefix + "intent:" + stage["actions"][0]["intent"]] = 1
        x[prefix + "relation:" + relation] = 1
        x[prefix + "topic:" + q] = 1
        x[prefix + "matches"] = int(q == focus)
        x[prefix + "carry"] = int(q == history.last)
        x[prefix + "reference"] = stage.get("reference", 0) / 15
        x[prefix + "multi"] = int(len(stage["actions"]) > 1)
        slots = [(s["name"], s["start"], s["end"]) for a in stage["actions"] for s in a["slots"]]
        x[prefix + "same_slots"] = int(slots == values)
        for name, count in Counter(s[0] for s in slots).items():
            x[prefix + "slot:" + name] = min(count, 3)
        for key in ("confidence", "question_confidence", "certainty"):
            if key in stage:
                x[prefix + key] = stage[key]
                x[prefix + "log:" + key] = logit_input(stage[key])
    return x


def encode(vocab, values):
    row = np.zeros(len(vocab), np.float32)
    for k, v in values.items():
        if k in vocab:
            row[vocab[k] - 1] = v
    return row


def forward(params, x):
    hidden = np.tanh(x @ params["input"] + params["bias"])
    return hidden @ params["output"] + params["offset"], hidden


def direct(result):
    return (
        len(result["actions"]) == 1
        and result["actions"][0]["intent"] in READ
        and min(result["confidence"], result.get("question_confidence", 0)) >= 0.7
        and not result.get("conflict", "").startswith(("ask_", "check_"))
    )


class Judge:
    def __init__(self, params, vocab):
        self.params = params
        self.vocab = vocab
        slope, _, limit, threshold = params["scale"]
        if not (slope > 0 and 0 <= limit <= 1 and 0.7 <= float(threshold) <= 1):
            raise ValueError("invalid calibration")

    def assess(self, proposal, tokens, history, trace):
        x = encode(self.vocab, signals(proposal, tokens, history, trace))
        logits, _ = forward(self.params, x)
        slope, bias, _, _ = self.params["scale"]
        trust = float(sigmoid(logits[0] * slope + bias))
        scores = softmax(logits[1:])
        index = int(scores.argmax())
        return trust, LABELS[index], float(scores[index])

    def resolve(self, proposal, tokens, history, trace):
        if proposal.get("conflict", "").startswith(("ask_", "check_")):
            return proposal
        trust, field, score = self.assess(proposal, tokens, history, trace)
        answered = direct(proposal)
        result = {**proposal, "reliability": trust} if answered else proposal
        _, _, limit, threshold = self.params["scale"]
        if field in ("direct", "outside") or score < threshold or (answered and trust > limit):
            return result
        if field == "minutes" and history.last not in BREAKS or field == "date" and history.last in LIVE:
            return result
        if any(a["intent"] not in READ | {"unknown"} for a in proposal["actions"]):
            return result
        if answered and proposal.get("relation") in ("carry", "repair") and proposal["confidence"] >= 0.9:
            bindings = [s for s in proposal["actions"][0]["slots"] if s["name"] == field]
            if (
                len(bindings) == 1
                and history.evidence.endswith("_" + field)
                and not doubts.refers_to_previous(tokens)
                and "choice" not in doubts.cues(tokens)
            ):
                return result
        doubt = trace[-1]
        action = doubt["actions"][0]
        slots = [s for s in action["slots"] if s["name"] == field]
        if len(slots) > 2 or doubt["confidence"] < 0.55:
            slots = []
        compare = (
            len(slots) == 1 and history.evidence == "other_" + field and doubts.refers_to_previous(tokens)
        )
        intent = "next_lesson" if history.last in LIVE else "schedule"
        result = {k: v for k, v in result.items() if k in ("schema", "version", "reliability")}
        return {
            **result,
            "question": history.last,
            "relation": "carry",
            "confidence": score,
            "question_confidence": score,
            "conflict": ("check_" if compare else "ask_") + field,
            "actions": [{**action, "intent": intent, "slots": slots}],
        }
