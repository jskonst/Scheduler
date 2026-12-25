import numpy as np

from ai.model import gru
from ai.schema import INTENTS, QUESTIONS, TAGS


def softmax(values):
    exp = np.exp(values - values.max(axis=-1, keepdims=True))
    return exp / exp.sum(axis=-1, keepdims=True)


def initialize(size, rng, width=48, hidden=48, questions=False, actions=INTENTS, extra_heads=None):
    arrays = {"embedding": rng.normal(0, 0.18, (size + 1, width))}
    arrays["embedding"][0] = 0
    for direction in ("left", "right"):
        for name, value in gru.weights(rng, width, hidden).items():
            arrays[direction + "." + name] = value
    heads = {"action": actions, "slot": TAGS}
    if questions:
        heads["question"] = QUESTIONS
    if extra_heads:
        heads.update(extra_heads)
    for head, labels in heads.items():
        arrays[head] = rng.normal(0, (hidden * 2) ** -0.5, (hidden * 2, len(labels)))
        arrays[head + ".bias"] = np.zeros(len(labels))
    return {key: value.astype(np.float32) for key, value in arrays.items()}


def forward(params, indices, rng=None, keys=None):
    active = indices[:, :, :1] != 0
    scale = np.maximum(1, (indices != 0).sum(axis=-1, keepdims=True)).astype(np.float32) ** -0.5
    x = params["embedding"][indices].sum(axis=2)
    if rng is not None:
        scale = scale * ((rng.random(x.shape) >= 0.15).astype(np.float32) / 0.85)
    x *= scale
    states = []
    caches = {}
    for direction, step in (("left", 1), ("right", -1)):
        weights = {k: params[direction + "." + k] for k in ("input", "state", "bias")}
        result, cache = gru.forward(x[::step], active[::step], weights)
        states.append(result[::step])
        caches[direction] = (step, weights, cache)
    representation = np.concatenate(states, axis=-1)
    probabilities = tuple(
        softmax(representation @ params[key] + params[key + ".bias"]) for key in ("action", "slot")
    )
    if "question" in params:
        pooled = (representation * active).sum(axis=0) / active.sum(axis=0).astype(np.float32)
        probabilities += tuple(
            softmax(pooled @ params[k] + params[k + ".bias"]) for k in pooled_heads(params)
        )
    if "pointer" in params:
        scores = np.einsum("bk,btk->bt", pooled @ params["pointer"], keys)
        probabilities += (softmax(np.where(keys.any(axis=2), scores, -1e9)),)
    return probabilities, (active, scale, x, caches, representation)


def pooled_heads(params):
    return ("question", *sorted(k for k in params if k.startswith("track_") and not k.endswith(".bias")))


def retain_distribution(delta, labels, teacher, weight):
    agreed = teacher.argmax(axis=-1) == labels
    rows = np.flatnonzero(agreed)
    delta[rows] -= weight * teacher[rows]
    delta[rows, labels[rows]] += weight


def gradients(params, indices, targets, rng, keys=None, teacher=None, retention=0.0):
    predictions, (active, scale, x, caches, representation) = forward(params, indices, rng, keys)
    grads = {}
    delta = np.zeros_like(representation)
    if len(predictions) != len(targets):
        raise ValueError("unexpected number of targets")
    for key, probs, labels in zip(("action", "slot"), predictions[:2], targets[:2], strict=True):
        dy = probs.reshape(-1, probs.shape[-1])
        dy[np.arange(len(dy)), labels.ravel()] -= 1
        if teacher is not None:
            reference = teacher[0 if key == "action" else 1].reshape(dy.shape)
            retain_distribution(dy, labels.ravel(), reference, retention)
        dy *= active.reshape(-1, 1) / active.sum()
        grads[key] = representation.reshape(-1, representation.shape[-1]).T @ dy
        grads[key + ".bias"] = dy.sum(axis=0)
        delta += (dy @ params[key].T).reshape(delta.shape)
    if "question" in params:
        mask = active.astype(np.float32) / active.sum(axis=0).astype(np.float32)
        pooled = (representation * mask).sum(axis=0)
        for i, key in enumerate(pooled_heads(params), start=2):
            dy, labels = predictions[i], targets[i]
            known = labels >= 0
            dy[~known] = 0
            dy[known, labels[known]] -= 1
            if teacher is not None and i < len(teacher):
                retain_distribution(dy, labels, teacher[i], retention)
            dy /= len(labels)
            grads[key] = pooled.T @ dy
            grads[key + ".bias"] = dy.sum(axis=0)
            delta += mask * (dy @ params[key].T)
    if "pointer" in params:
        labels = targets[-1]
        known = labels >= 0
        scores = predictions[-1]
        scores[~known] = 0
        scores[known, labels[known]] -= 1
        query = np.einsum("bt,btk->bk", scores, keys) / max(1, int(known.sum()))
        grads["pointer"] = (representation * mask).sum(axis=0).T @ query
        delta += mask * (query @ params["pointer"].T)
    dx = np.zeros_like(x)
    for direction, d in zip(("left", "right"), np.split(delta, 2, axis=-1)):
        step, weights, cache = caches[direction]
        grad, partial = gru.backward(x[::step], active[::step], weights, cache, d[::step])
        dx += grad[::step]
        grads.update({direction + "." + k: v for k, v in partial.items()})
    emb = np.zeros_like(params["embedding"])
    time, sample, channel = indices.nonzero()
    np.add.at(emb, indices[time, sample, channel], (dx * scale)[time, sample])
    grads["embedding"] = emb
    return grads


class Adam:
    def __init__(self, params, rate=0.005):
        self.rate = rate
        self.step = 0
        self.mean = {k: np.zeros_like(v) for k, v in params.items()}
        self.square = {k: np.zeros_like(v) for k, v in params.items()}

    def update(self, params, grads):
        self.step += 1
        rate = self.rate * (1 - 0.999**self.step) ** 0.5 / (1 - 0.9**self.step)
        for key, grad in grads.items():
            m, v = self.mean[key], self.square[key]
            m *= 0.9
            m += 0.1 * grad
            v *= 0.999
            v += 0.001 * grad**2
            params[key] -= rate * m / (np.sqrt(v) + 1e-8)
