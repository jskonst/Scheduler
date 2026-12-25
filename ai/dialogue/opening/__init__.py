import re
from collections import Counter

from ai.dialogue.audit.resolve import DATE_WORDS, LEXICON
from ai.dialogue.replay.resolve import EXCLUDE
from ai.model import features, network
from ai.schema import CONTEXTS, INTENTS, QUESTIONS, TAGS, decode

GROUP = re.compile(r"(?:[a-zа-я]{1,6}|0{1,3})[-/]0{1,5}[a-zа-я]?")
MARKERS = ("по", "про", "предмет", "дисциплина")
FILLER = (
    "пожалу",
    "плиз",
    "помог",
    "подскаж",
    "скаж",
    "чекн",
    "хоч",
    "нуж",
    "глян",
    "покаж",
    "показ",
    "гляде",
    "посмотр",
    "интерес",
    "мог",
    "мож",
    "групп",
    "хотел",
    "очень",
    "имеет",
    "буд",
    "если",
    "мне",
    "тако",
    "како",
    "каки",
    "проверь",
)


def cue(word):
    if GROUP.fullmatch(word):
        return "group"
    if word.startswith(DATE_WORDS):
        return "date"
    if word in MARKERS:
        return "marker"
    if word.startswith(EXCLUDE) or word in {"или", "либо", "окно", "минут", "обед", "сейчас", "кто"}:
        return "other"
    if word in {"во", "в", "на", "за", "у", "для", "с", "от", "под", "к"}:
        return "prep"
    if word.startswith(FILLER):
        return "filler"
    if word.startswith(("закон", "конча", "кончит", "заверш", "отуч")):
        return "last"
    if word.startswith(("сосч", "скока", "подсчит", "насчит", "сколк")):
        return "count"
    for kind in ("first", "last", "count", "day", "next"):
        if word.startswith(LEXICON[kind]):
            return kind
    if word.endswith(("ется", "ишь", "емся", "ешь", "ются", "лся", "лись", "имся")):
        return "verb"
    return "word" if word.replace("-", "").isalpha() else "punct"


def initialize(size, rng):
    return network.initialize(
        size, rng, width=24, hidden=32, questions=True, extra_heads={"track_request": ("pass", "schedule")}
    )


def terms(token):
    word = token.key
    return (
        "word:" + word,
        "prefix:" + word[:4],
        "ending:" + word[-2:],
        "length:" + str(min(len(word), 10)),
        "cue:" + cue(word),
    )


def vocabulary(rows):
    counts = Counter(k for row in rows for token in row.tokens for k in terms(token))
    keys = ["context:" + c for c in CONTEXTS] + ["open", "left", "right", "after", "inside"]
    keys += sorted(k for k, n in counts.items() if n >= 4)
    return {k: i + 1 for i, k in enumerate(keys)}


def encode(vocab, tokens, mask=()):
    rows = []
    distance = 0
    for i, token in enumerate(tokens):
        word, prefix, *rest = terms(token)
        values = [vocab["context:free"]]
        if i not in mask and word in vocab:
            values.append(vocab[word])
        else:
            values.append(vocab["open"])
        if i not in mask and prefix in vocab:
            values.append(vocab[prefix])
        values.extend(vocab[k] for k in rest if k in vocab)
        if distance and rest[-1] in ("cue:word", "cue:prep"):
            values.append(vocab["after" if distance == 1 else "inside"])
            distance += 1
        else:
            distance = int(rest[-1] == "cue:marker")
        if i == 0:
            values.append(vocab["left"])
        if i == len(tokens) - 1:
            values.append(vocab["right"])
        rows.append(values)
    return rows


class Opening:
    def __init__(self, params, vocab):
        self.params, self.vocab = params, vocab

    def predict(self, tokens):
        prediction = self._predict(tokens)
        action, topic, confidence, question_score = prediction
        if not 0.5 <= confidence < 0.8 or question_score < 0.9:
            return prediction
        slots = {s["name"]: s for s in action["slots"]}
        if slots.keys() != {"subject", "date", "group"}:
            return prediction
        subject = slots["subject"]
        mask = {
            i
            for i, t in enumerate(tokens)
            if subject["start"] <= t.start < subject["end"] and len(t.key) > 2 and cue(t.key) == "word"
        }
        if mask:
            other, kind, score, certainty = self._predict(tokens, mask)
            if other == action and kind == topic and score >= 0.8 and certainty >= 0.9:
                return action, topic, score, min(question_score, certainty)
        return prediction

    def _predict(self, tokens, mask=()):
        x = features.batch([encode(self.vocab, tokens, mask)])
        (actions, slots, questions, request), _ = network.forward(self.params, x)
        schedule = actions[:, 0, INTENTS.index("schedule")]
        slots = slots[:, 0]
        labels = [TAGS[i] for i in slots.argmax(axis=1)]
        action = decode(tokens, ["schedule"] * len(tokens), labels)[0]
        score = min(request[0, 1], schedule.mean(), slots.max(axis=1).min())
        return action, QUESTIONS[questions[0].argmax()], float(score), float(questions.max())
