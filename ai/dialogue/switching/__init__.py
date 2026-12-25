from ai.dialogue import opening, tracking
from ai.dialogue.replay import MODES
from ai.model import features, network
from ai.schema import QUESTIONS, TAGS, decode

HEADS = {**tracking.HEADS, "track_topic": ("keep", "set")}
FLAGS = ("group_active", "subject_active", "other_day")
CUES = (
    "reference",
    "filter",
    "different",
    "same",
    "reset",
    "uncertain",
    "alternative",
    "first",
    "last",
    "count",
    "day",
    "date",
    "group",
    "marker",
    "prep",
    "word",
    "filler",
    "other",
    "verb",
    "punct",
)


def cue(word):
    if word in ("ней", "нему", "нему-то", "ней-то", "нее", "нем", "него"):
        return "reference"
    if word in ("либо", "или"):
        return "alternative"
    if word.startswith(("предмет", "дисциплин", "фильтр", "отбор")):
        return "filter"
    if word.startswith(("неопредел", "забыл", "сомнева", "пута", "запута", "уверен", "решил", "вспомн")):
        return "uncertain"
    if word.startswith(
        ("убира", "убер", "сброс", "сним", "без", "целом", "всем", "всех", "общий", "целиком")
    ):
        return "reset"
    if word in (
        "тот",
        "ту",
        "та",
        "же",
        "том",
        "тому",
        "этому",
        "этой",
        "этот",
        "аналогично",
        "также",
        "оставь",
    ):
        return "same"
    if word.startswith(("вместо", "помен", "замен", "друг", "смени", "переключ")):
        return "different"
    if word.startswith(("счита", "сосчит", "числ", "насчит", "подсчит")):
        return "count"
    if word.startswith(("начн", "начина", "перв", "раньш")):
        return "first"
    return opening.cue(word)


def vocabulary(rows):
    vocab = opening.vocabulary(rows)
    for key in [
        *("hint:" + v for v in CUES),
        *("last:" + v for v in QUESTIONS),
        *(f"{name}:{v}" for name in FLAGS for v in (False, True)),
        "changed",
        "stable",
    ]:
        vocab[key] = len(vocab) + 1
    return vocab


def initialize(size, rng):
    return network.initialize(
        size, rng, width=24, hidden=32, questions=True, actions=MODES, extra_heads=HEADS
    )


class Switching:
    def __init__(self, params, vocab):
        self.params, self.vocab = params, vocab

    def inputs(self, tokens, h, mask=()):
        rows = opening.encode(self.vocab, tokens, mask)
        context = [
            self.vocab["last:" + h.last],
            self.vocab["changed" if len(h.changes) > 1 and h.changes[1] else "stable"],
        ]
        context.extend(self.vocab[f"{name}:{getattr(h, name)}"] for name in FLAGS)
        for t, row in zip(tokens, rows, strict=True):
            tag = self.vocab.get("hint:" + cue(t.key), self.vocab["hint:word"])
            row.extend((tag, tag, *context))
        return rows

    def predict(self, tokens, h):
        x = features.batch([self.inputs(tokens, h)])
        heads, _ = network.forward(self.params, x)
        actions, tags, questions = heads[:3]
        probs = actions[:, 0].mean(axis=0)
        mode = MODES[int(probs.argmax())]
        fields = {
            name[6:]: HEADS[name][int(head[0].argmax())]
            for name, head in zip(sorted(HEADS), heads[3:], strict=True)
        }
        carry = fields.pop("topic") == "keep"
        topic = h.last if carry else QUESTIONS[int(questions[0].argmax())]
        labels = [TAGS[i] for i in tags[:, 0].argmax(axis=1)]
        action = decode(tokens, ["schedule"] * len(tokens), labels)[0]
        score = min(probs.max(), tags.max(axis=2).min(), *(head.max() for head in heads[3:]))
        if not carry:
            score = min(score, questions.max())
        return mode, topic, fields, action, float(probs.max() if mode in ("ask", "pass") else score)
