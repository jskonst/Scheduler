from dataclasses import dataclass

import numpy as np

from ai.dialogue import tracking
from ai.model import features, network

KEYS = (*tracking.FIELDS, "topic")
OPS = ("keep", "back", "initial")
MODES = ("pass", "edit", "ask", "start", "previous")
HEADS = {"track_" + k: OPS for k in KEYS}
VERDICTS = ("pass", "accept", "revise", "clarify")
WIDTH = len(MODES) * 2 + len(KEYS) * 4 + 4


@dataclass(frozen=True)
class Plan:
    mode: str
    ops: tuple = ()


def initialize(size, rng):
    params = network.initialize(
        size, rng, width=32, hidden=32, questions=True, actions=MODES, extra_heads=HEADS
    )
    for name, n, m in (("compare", WIDTH, 32), ("verdict", 32, len(VERDICTS))):
        params[name] = rng.normal(0, n**-0.5, (n, m)).astype(np.float32)
        params[name + ".bias"] = np.zeros(m, dtype=np.float32)
    return params


def proposal(result, history):
    if (
        result.get("confidence", 0) < 0.7
        or result.get("question_confidence", 0) < 0.7
        or len(result.get("actions", [])) != 1
        or result["actions"][0]["slots"]
    ):
        return Plan("pass")
    fields = result.get("tracking")
    index = result.get("reference", 0)
    if index and (not fields or "back" not in fields.values()):
        if index == len(history.topics):
            return Plan("start")
        if index == 2:
            return Plan("previous")
        return Plan("pass")
    if not fields:
        return Plan("pass")
    ops = [fields[k] for k in tracking.FIELDS]
    if result.get("question") in ("gaps", "lunch") and ops[2] == "reset":
        ops[2] = "keep"
    ref = result.get("topic_reference")
    if not ref and result.get("question") != history.last:
        return Plan("pass")
    ops.append(("initial" if ref == len(history.topics) else "back") if ref else "keep")
    return Plan("edit", tuple(ops))


def topic_index(history, op):
    if op == "initial":
        return len(history.topics) - 1
    return next((i for i, t in enumerate(history.topics) if t != history.last), 0)


def available(plan, h):
    if plan.mode in ("start", "previous"):
        return len(h.topics) >= 2
    if plan.mode != "edit":
        return True
    for i, op in enumerate(plan.ops[:3]):
        if op == "back" and not any(mask & (1 << i) for mask in h.changes):
            return False
    return plan.ops[3] == "keep" or topic_index(h, plan.ops[3]) > 0


def compare_features(modes, fields, candidate, h):
    mode = MODES[int(modes.argmax())]
    ops = tuple(OPS[int(p.argmax())] for p in fields) if mode == "edit" else ()
    decision = Plan(mode, ops)
    vec = [*modes, *(float(k == candidate.mode) for k in MODES)]
    confidence = float(modes.max())
    for i, probs in enumerate(fields):
        op = candidate.ops[i] if candidate.ops else "keep"
        chosen = probs[OPS.index(op)] if op in OPS else 0
        vec.extend((probs.max(), chosen, probs[0], float(not ops or op == ops[i])))
        if ops:
            confidence = min(confidence, float(probs.max()))
    vec.extend(
        (
            float(decision == candidate),
            confidence,
            float(available(decision, h)),
            float(available(candidate, h)),
        )
    )
    return decision, confidence, np.array(vec, dtype=np.float32)


def classify(params, x):
    hidden = np.tanh(x @ params["compare"] + params["compare.bias"])
    return network.softmax(hidden @ params["verdict"] + params["verdict.bias"]), hidden


class Review(tracking.Tracker):
    def predict(self, result, tokens, history):
        inputs = features.batch([self.inputs(tokens, history)])
        heads, _ = network.forward(self.params, inputs)
        fields = {k[6:]: p[0] for k, p in zip(sorted(HEADS), heads[3:], strict=True)}
        current = proposal(result, history)
        plan, confidence, x = compare_features(
            heads[0][:, 0].mean(axis=0), [fields[k] for k in KEYS], current, history
        )
        probs, _ = classify(self.params, x)
        return plan, confidence, VERDICTS[int(probs.argmax())], float(probs.max())
