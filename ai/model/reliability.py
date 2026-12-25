import math

import numpy as np

from ai.schema import WRITE_INTENTS


def validate(weights):
    if weights is not None and (
        weights.shape != (2,)
        or weights.dtype != np.float32
        or not np.isfinite(weights).all()
        or (weights < 0.2).any()
        or (weights > 2).any()
    ):
        raise ValueError("invalid calibration weights")
    return weights


def probability(score, weights):
    if score in (0.0, 0.7, 1.0):
        return score
    slope = float(weights[int(score > 0.7)])
    pivot = math.log(0.7 / 0.3)
    logit = math.log(score / (1 - score))
    return 1 / (1 + math.exp(-pivot - slope * (logit - pivot)))


def reconcile(current, previous, tokens):
    actions = current["actions"]
    prior = previous["actions"]
    score = current["confidence"]
    old = previous["confidence"]
    if current.get("conflict") or any(a["intent"] in WRITE_INTENTS for a in prior):
        return current
    if len(prior) == 1 and prior[0]["intent"] == "unknown" and old >= 0.7:
        negated = any(t.key in {"не", "нет", "никогда"} for t in tokens)
        if negated or (len(actions) == 1 and actions[0]["intent"] == "unknown" and old > score):
            return previous
        if old >= 0.9 and len(actions) == 1 and actions[0]["intent"] in {"schedule", "next_lesson"}:
            if not any(s["name"] in {"group", "date"} for s in actions[0]["slots"]):
                return previous
    if any(a["intent"] in WRITE_INTENTS for a in actions):
        return current
    if actions == prior and current.get("question") == previous.get("question"):
        if score and old:
            return {**current, "confidence": (score + old) / 2}
        return current
    if len(actions) == len(prior) == 1 and actions[0]["intent"] == prior[0]["intent"] and old > score + 0.1:
        if prior[0]["intent"] in {"teacher", "export"}:
            return previous
    if score > 0.7 and old > 0.7:
        return {**current, "confidence": 0.7 + 0.5 * (score - 0.7)}
    return current


def apply(result, weights):
    current = result["confidence"]
    predicted = probability(current, weights)
    if any(a["intent"] in WRITE_INTENTS for a in result["actions"]):
        predicted = min(predicted, current)
    return {**result, "confidence": predicted}
