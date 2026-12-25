import re
from collections import Counter

import numpy as np

from ai.schema import CONTEXTS


def terms(token):
    word = token.key
    shape = re.sub(r"[^\W\d_]+", "a", word)
    shape = re.sub(r"0+", "0", shape)
    features = ["w:" + word, "shape:" + shape, "len:" + str(min(len(word), 10))]
    if "-" in word and word[0].isalpha():
        features.append("prefix:" + str(min(3, word.index("-"))))
    if token.value.istitle():
        features.append("title")
    if token.value.isupper():
        features.append("upper")
    padded = "^" + word + "$"
    for size in (2, 3):
        features.extend(padded[i : i + size] for i in range(len(padded) - size + 1))
    return features


def vocabulary(examples):
    count = Counter(term for item in examples for token in item.tokens for term in terms(token))
    keys = ["context:" + c for c in CONTEXTS] + sorted(k for k, n in count.items() if n >= 2)
    return {key: i + 1 for i, key in enumerate(keys)}


def encode(vocab, context, tokens):
    rows = []
    for t in tokens:
        ids = [vocab["context:" + context]]
        ids.extend(vocab[k] for k in terms(t) if k in vocab)
        rows.append(ids)
    return rows


def batch(rows):
    steps = max(map(len, rows))
    width = max(len(word) for row in rows for word in row)
    indices = np.zeros((steps, len(rows), width), dtype=np.int32)
    for i, row in enumerate(rows):
        for j, ids in enumerate(row):
            indices[j, i, : len(ids)] = ids
    return indices
