import numpy as np

from ai.dialogue.planning.candidates import WIDTH, options

HIDDEN = 48
SHAPES = {"input": (WIDTH, HIDDEN), "bias": (HIDDEN,), "score": (HIDDEN,)}


class ListwiseRanker:
    def __init__(self, params):
        if set(params) != set(self.shapes) or any(
            p.dtype != np.float32 or p.shape != self.shapes[k] or not np.isfinite(p).all()
            for k, p in params.items()
        ):
            raise ValueError("invalid planner parameters")
        self.params = params

    def forward(self, features):
        p = self.params
        hidden = np.tanh(features @ p["input"] + p["bias"])
        return hidden, hidden @ p["score"]


class Planner(ListwiseRanker):
    shapes = SHAPES

    def choose(self, keys, history):
        plans, x = options(keys, history)
        if not plans:
            return None, 0.0, 0.0
        _, logits = self.forward(x)
        probabilities = np.exp(logits - logits.max())
        probabilities /= probabilities.sum()
        second, best = np.argsort(probabilities)[-2:]
        return plans[best], float(probabilities[best]), float(probabilities[best] - probabilities[second])
