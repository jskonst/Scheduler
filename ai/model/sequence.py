import numpy as np

from ai.model import slot_chains
from ai.schema import INTENTS, TAGS, WRITE_INTENTS

WRITE = np.array([label in WRITE_INTENTS for label in INTENTS])


def estimate(rows):
    counts = np.full((len(INTENTS), len(INTENTS)), 0.5, dtype=np.float64)
    slots = np.zeros((len(INTENTS), len(TAGS)), dtype=np.float32)
    slots[:, 0] = 1
    for row in rows:
        previous = None
        for intent, tag in zip(row.intents, row.tags, strict=True):
            current = INTENTS.index(intent)
            slots[current, TAGS.index(tag)] = 1
            if previous is not None:
                counts[previous, current] += 1
            previous = current
    return {
        "transitions": (counts / counts.sum(axis=1, keepdims=True)).astype(np.float32),
        "slot_support": slots,
    }


def resolve(action, slot, transitions, slot_support, clause=None, slot_edges=None):
    emissions = np.maximum(action.astype(np.float64), 1e-12)
    if clause is not None:
        best = int(clause.argmax())
        if best < len(INTENTS) and not WRITE[best] and clause[best] >= 0.9:
            emissions[:, best] *= 1 + 4 * clause[best]
    alpha = np.empty_like(emissions)
    alpha[0] = emissions[0]
    for i in range(1, len(emissions)):
        step = (alpha[i - 1] @ transitions) * emissions[i]
        alpha[i] = step / step.sum()
    beta = np.ones(len(INTENTS))
    posterior = np.empty_like(alpha)
    for i in reversed(range(len(emissions))):
        step = alpha[i] * beta
        posterior[i] = step / step.sum()
        beta = transitions @ (emissions[i] * beta)
        beta /= beta.sum()
    actions = posterior.argmax(axis=1)
    if clause is not None and WRITE[actions].any() and (actions == INTENTS.index("unknown")).any():
        return np.full_like(actions, INTENTS.index("unknown")), np.zeros_like(actions), 0.0
    supported = slot * slot_support[actions]
    if slot_edges is None:
        tags = supported.argmax(axis=1)
        certainty = supported.max(axis=1).min()
    else:
        tags, certainty = slot_chains.resolve(actions, supported, slot_edges)
    confidence = min(posterior.max(axis=1).min(), certainty)
    writes = WRITE[actions]
    if writes.any():
        confidence = min(
            confidence, action[writes][:, WRITE].sum(axis=1).min(), supported[writes, tags[writes]].min()
        )
    return actions, tags, confidence


def reconcile(tokens, result):
    if len(result["actions"]) != 1:
        return
    action = result["actions"][0]
    intent = action["intent"]
    if intent == "unknown" and not any(t.key in {"не", "нет"} for t in tokens):
        action["slots"] = [
            s
            for s in action["slots"]
            if s["name"] != "note" or (s["start"], s["end"]) == (action["start"], action["end"])
        ]
    if intent not in {"schedule", "next_lesson"} or result.get("question_confidence", 0) < 0.9:
        return
    live = result["question"] in {"current", "next"}
    if live and any(s["name"] != "group" for s in action["slots"]):
        return
    action["intent"] = "next_lesson" if live else "schedule"


def align_clauses(tokens, actions):
    if len(actions) != 2 or any(a["intent"] == "unknown" for a in actions):
        return
    left, right = actions
    if not left["slots"] or not right["slots"]:
        return
    low = left["slots"][-1]["end"]
    high = right["slots"][0]["start"]
    if low >= high:
        return
    separators = []
    connectors = []
    for i, token in enumerate(tokens):
        if not low <= token.start < high:
            continue
        if token.value in {",", ";"}:
            separators.append(i + 1)
        elif token.key in {"и", "а", "плюс"}:
            connectors.append(i)
    candidates = separators or connectors
    if len(candidates) != 1:
        return
    boundary = candidates[0]
    if not 0 < boundary < len(tokens) or tokens[boundary].start > high:
        return
    left["end"], right["start"] = tokens[boundary - 1].end, tokens[boundary].start
