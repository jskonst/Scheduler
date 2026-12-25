import math
from collections import Counter

from ai.schema import tokenize


def grams(text, context):
    line = " ".join([context] + [t.key for t in tokenize(text)])
    return Counter(line[i : i + 3] for i in range(len(line) - 2))


def intent_sequence(labels):
    return tuple(value for i, value in enumerate(labels) if not i or value != labels[i - 1])


def compare(train, validation):
    prototypes = {}
    for item in train:
        key = intent_sequence(item.intents)
        prototypes.setdefault(key, Counter()).update(grams(item.text, item.context))
    norms = {key: math.sqrt(sum(x * x for x in vector.values())) for key, vector in prototypes.items()}
    correct = 0
    for item in validation:
        query = grams(item.text, item.context)
        prediction = max(
            prototypes,
            key=lambda k: sum(count * prototypes[k][gram] for gram, count in query.items()) / norms[k],
        )
        correct += prediction == intent_sequence(item.intents)
    return correct
