from ai.dialogue import tracking
from ai.dialogue.replay import Replay


def terms(rows):
    vocab = tracking.terms(rows)
    for k in ("depth", "held"):
        for bucket in range(5):
            vocab[f"{k}:{bucket}"] = len(vocab) + 1
    return vocab


def bucket(n):
    return min(n.bit_length(), 4)


class Subjects(Replay):
    def inputs(self, tokens, h):
        rows = super().inputs(tokens, h)
        depth = len(h.topics)
        held = next((i for i, mask in enumerate(h.changes) if mask & 4), depth) if h.subject_active else 0
        flags = [self.vocab[f"depth:{bucket(depth)}"], self.vocab[f"held:{bucket(held)}"]]
        for row in rows:
            row.extend(flags)
        return rows
