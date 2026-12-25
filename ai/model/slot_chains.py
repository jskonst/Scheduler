import numpy as np

from ai.schema import INTENTS, TAGS

BOUNDARY = len(TAGS)
SHAPE = (len(INTENTS), BOUNDARY + 1, BOUNDARY + 1)


def legal():
    edges = np.ones(SHAPE[1:], dtype=bool)
    for i, tag in enumerate(TAGS):
        if tag.startswith("I-"):
            edges[:, i] = False
            edges[i, i] = edges[TAGS.index("B-" + tag[2:]), i] = True
    return edges


def estimate(rows):
    counts = np.zeros(SHAPE)
    for row in rows:
        last, previous = None, BOUNDARY
        for intent, label in zip(row.intents, row.tags, strict=True):
            current, tag = INTENTS.index(intent), TAGS.index(label)
            if current != last and last is not None:
                counts[last, previous, BOUNDARY] += 1
                previous = BOUNDARY
            counts[current, previous, tag] += 1
            previous, last = tag, current
        counts[last, previous, BOUNDARY] += 1
    marginal = counts.sum(axis=1, keepdims=True) + 1.0
    marginal /= marginal.sum(axis=2, keepdims=True)
    conditional = (counts + 10 * marginal) / (counts.sum(axis=2, keepdims=True) + 10)
    lift = np.clip(conditional / marginal, 0.025, 20.0) ** 0.4
    return np.where(legal(), lift, 0).astype(np.float32)


def decode(emission, edges):
    local = emission.argmax(axis=1)
    minimum = emission.max(axis=1).min()
    if minimum >= 0.7 and edges[BOUNDARY, local[0]] and edges[local[:-1], local[1:]].all():
        return local, minimum
    scores = np.maximum(emission.astype(np.float64), 1e-30)
    steps = edges[:-1, :-1]
    scores[0] *= edges[BOUNDARY, :-1]
    scores[-1] *= edges[:-1, BOUNDARY]
    forward = np.empty_like(scores)
    forward[0] = best = scores[0]
    paths = []
    for pos in range(1, len(scores)):
        forward[pos] = (forward[pos - 1] @ steps) * scores[pos]
        forward[pos] /= forward[pos].sum()
        options = best[:, None] * steps
        paths.append(options.argmax(axis=0))
        best = options.max(axis=0) * scores[pos]
        best /= best.max()
    labels = np.empty(len(scores), dtype=np.intp)
    labels[-1] = best.argmax()
    for pos in reversed(range(len(paths))):
        labels[pos] = paths[pos][labels[pos + 1]]
    backward = np.ones(len(TAGS))
    confidence = 1.0
    for pos in reversed(range(len(scores))):
        posterior = forward[pos] * backward
        confidence = min(confidence, posterior[labels[pos]] / posterior.sum())
        backward = steps @ (scores[pos] * backward)
        backward /= backward.sum()
    return labels, confidence


def resolve(actions, supported, transitions):
    tags = np.empty(len(actions), dtype=np.intp)
    start, confidence = 0, 1.0
    for end in range(1, len(actions) + 1):
        if end < len(actions) and actions[start] == actions[end]:
            continue
        tags[start:end], score = decode(supported[start:end], transitions[actions[start]])
        confidence = min(confidence, score)
        start = end
    return tags, confidence
