import numpy as np

from ai.dialogue.planning import ListwiseRanker
from ai.model.catalog import WIDTH

EVIDENCE = WIDTH + 8
INPUT = WIDTH + EVIDENCE + 1
HIDDEN = 32


def matrix(rows, evidence):
    x = np.zeros((len(rows) + 1, INPUT), dtype=np.float32)
    x[:-1, :WIDTH] = rows
    x[:-1, WIDTH:-1] = evidence
    x[-1, -1] = 1
    return x


class Grounder(ListwiseRanker):
    shapes = {"input": (INPUT, HIDDEN), "bias": (HIDDEN,), "score": (HIDDEN,)}

    def scores(self, rows, evidence):
        _, logits = self.forward(matrix(rows, evidence))
        p = np.exp(logits - logits.max())
        return (p / p.sum()).tolist()
