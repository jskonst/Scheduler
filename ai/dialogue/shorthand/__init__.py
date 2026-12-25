import numpy as np

from ai.dialogue.planning import ListwiseRanker
from ai.schema import Token

WIDTH = 16


def compact_initials(tokens):
    result = []
    i = 0
    while i < len(tokens):
        token = tokens[i]
        if result and result[-1].key in ("по", "про") and len(token.value) == 1 and token.value.isalpha():
            end = i
            while end + 2 < len(tokens) and tokens[end + 1].value == ".":
                letter = tokens[end + 2]
                if len(letter.value) != 1 or not letter.value.isalpha():
                    break
                if (
                    letter.start > tokens[end + 1].end
                    and letter.value.islower()
                    and letter.key in ("в", "у", "и", "с", "а", "к")
                ):
                    break
                end += 2
            if end > i:
                value = "".join(t.value for t in tokens[i : end + 1 : 2])
                token = Token(value, token.start, tokens[end].end)
                i = end
        result.append(token)
        i += 1
    return result


def subject_slots(result, tokens):
    actions = result["actions"]
    if len(actions) != 1 or actions[0]["intent"] != "schedule" or result.get("conflict"):
        return result
    slots = actions[0]["slots"]
    if any(s["name"] == "subject" for s in slots):
        return result
    initials = [t for t in tokens if t.end - t.start > len(t.value)]
    if len(initials) == 1 and not result.get("review") and result.get("question") not in ("lunch", "gaps"):
        t = initials[0]
        if not any(s["start"] < t.end and s["end"] > t.start for s in slots):
            slots.append(dict(name="subject", start=t.start, end=t.end))
            slots.sort(key=lambda slot: slot["start"])
            if "tracking" in result:
                result["tracking"]["subject"] = "set"
            return result
    if not any(s["name"] == "group" for s in slots):
        return result
    for slot in slots:
        if slot["name"] != "university":
            continue
        for i, t in enumerate(tokens):
            if t.start == slot["start"] and t.end == slot["end"] and i and tokens[i - 1].key == "по":
                if t.value.islower() and any(w.key in ("пар", "занятий", "лекций") for w in tokens[: i - 1]):
                    slot["name"] = "subject"
    return result


def matrix(rows):
    x = np.zeros((len(rows) + 1, WIDTH + 1), dtype=np.float32)
    x[:-1, :-1] = rows
    x[-1, -1] = 1
    return x


class Shorthand(ListwiseRanker):
    shapes = {"input": (WIDTH + 1, 32), "bias": (32,), "score": (32,)}

    def scores(self, rows):
        _, logits = self.forward(matrix(rows))
        p = np.exp(logits - logits.max())
        return (p / p.sum()).tolist()
