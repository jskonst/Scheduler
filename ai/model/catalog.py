import numpy as np

WIDTH = 14
SHAPES = {"input": (WIDTH, 20), "hidden": (20,), "output": (20, 3), "bias": (3,)}


class Ranker:
    def __init__(self, params):
        if params.keys() != SHAPES.keys() or any(
            a.shape != SHAPES[k] or a.dtype != np.float32 or not np.isfinite(a).all()
            for k, a in params.items()
        ):
            raise ValueError("invalid catalog parameters")
        self.params = params

    def forward(self, x):
        p = self.params
        h = np.tanh(x @ p["input"] + p["hidden"])
        z = h @ p["output"] + p["bias"]
        exp = np.exp(z - z.max(axis=1, keepdims=True))
        return h, exp / exp.sum(axis=1, keepdims=True)

    def scores(self, rows):
        return self.forward(np.asarray(rows, dtype=np.float32))[1]
