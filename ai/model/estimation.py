import math

import numpy as np

from ai.schema import WRITE_INTENTS


def log_odds(p):
    p = max(0.001, min(0.999, p))
    return math.log(p / (1 - p))


def features(result, previous, tokens, vocab):
    actions = result["actions"]
    slots = [slot for a in actions for slot in a["slots"]]
    words = [
        t for t in tokens if t.value.isalpha() and not any(s["start"] <= t.start < s["end"] for s in slots)
    ]
    unseen = sum("w:" + t.key not in vocab for t in words)
    confidence = result["confidence"]
    agrees = actions == previous["actions"]
    return np.array(
        [
            1.0,
            log_odds(confidence),
            log_odds(previous["confidence"]) if agrees else 0.0,
            not agrees,
            result.get("question") != previous.get("question"),
            min(3, unseen),
            unseen / max(1, len(words)),
            len(actions) > 1,
            len(slots) > 1,
            actions[0]["intent"] == "unknown",
            confidence == 0.0,
            any(a["intent"] in WRITE_INTENTS for a in actions),
        ],
        dtype=np.float64,
    )


PRIOR = np.array([0.0, 0.65, 0.05, -0.6, -0.2, -0.15, -0.3, -0.15, 0.0, 0.0, 0.0, 0.0])


class Estimator:
    def __init__(self, weights):
        if (
            weights.shape != PRIOR.shape
            or weights.dtype != np.float32
            or not np.isfinite(weights).all()
            or abs(weights).max() > 10
            or weights[1] < 0
        ):
            raise ValueError("invalid reliability estimator")
        self.weights = weights

    def apply(self, result, previous, tokens, vocab):
        raw = result["confidence"]
        logit = float(features(result, previous, tokens, vocab) @ self.weights)
        probability = 1 / (1 + math.exp(-logit))
        confidence = raw + abs(raw - 0.7) * (probability - raw)
        if not raw or any(a["intent"] in WRITE_INTENTS for a in result["actions"]):
            confidence = min(raw, confidence)
        return {**result, "reliability": probability, "confidence": confidence}
