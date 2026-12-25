from ai.dialogue import History, encode, vocabulary
from ai.model import features, network
from ai.schema import QUESTIONS, TAGS, decode

FIELDS = ("group", "date", "subject")
SOURCES = ("set", "keep", "reset", "back")
MODES = ("pass", "carry", "request")
HEADS = {"track_" + name: SOURCES for name in FIELDS}
FLAGS = ("group_active", "subject_active", "other_day")
LEXICAL = ("group", "date", "subject", "word", "unknown")


def initialize(size, rng):
    return network.initialize(
        size, rng, width=32, hidden=32, questions=True, actions=MODES, extra_heads=HEADS
    )


def terms(rows):
    vocab = vocabulary(rows)
    for name in FLAGS:
        for value in (False, True):
            vocab[f"{name}:{value}"] = len(vocab) + 1
    for label in LEXICAL:
        vocab["lex:" + label] = len(vocab) + 1
    labels = {}
    for sample in rows:
        for token, label in zip(sample.tokens, sample.example.tags, strict=True):
            labels.setdefault(token.key, set()).add(label[2:] if label != "O" else "word")
    for word, names in sorted(labels.items()):
        if len(names) == 1:
            vocab["known:" + next(iter(names)) + ":" + word] = len(vocab) + 1
    return vocab


class Tracker:
    def __init__(self, params, vocab):
        self.params = params
        self.vocab = vocab

    def inputs(self, tokens, h):
        rows = encode(self.vocab, tokens, h)
        flags = [self.vocab[f"{name}:{getattr(h, name)}"] for name in FLAGS]
        for token, row in zip(tokens, rows, strict=True):
            label = next((name for name in LEXICAL if f"known:{name}:{token.key}" in self.vocab), "unknown")
            row.extend([self.vocab["lex:" + label]] * 3)
            row.extend(flags)
        return rows

    def predict(self, tokens, history):
        h = history or History()
        inputs = features.batch([self.inputs(tokens, h)])
        heads, _ = network.forward(self.params, inputs)
        action, tags, question = heads[:3]
        modes = action[:, 0].mean(axis=0)
        mode = MODES[int(modes.argmax())]
        topic = h.last if mode == "carry" else QUESTIONS[int(question[0].argmax())]
        intent = "next_lesson" if topic in ("current", "next") else "schedule"
        actions = decode(tokens, [intent] * len(tokens), [TAGS[i] for i in tags[:, 0].argmax(axis=1)])
        track = {
            name[6:]: SOURCES[int(scores[0].argmax())]
            for name, scores in zip(sorted(HEADS), heads[3:], strict=True)
        }
        confidence = min(modes.max(), tags.max(axis=-1).min(), *(scores.max() for scores in heads[3:]))
        return dict(
            actions=actions,
            tracking=track,
            question=topic,
            mode=mode,
            confidence=float(confidence),
            question_confidence=float(modes.max() if mode == "carry" else question.max()),
        )


def plausible_subject(slot, tokens, vocab, prior):
    words = [t.key for t in tokens if slot["start"] <= t.start < slot["end"]]
    if not words or slot["end"] - slot["start"] > 100:
        return False
    if all("known:subject:" + w in vocab for w in words):
        return True
    if any("known:word:" + w in vocab or not w.isalpha() for w in words):
        return False
    before = [t.key for t in tokens if t.start < slot["start"]]
    return bool(
        before
        and before[-1] in ("по", "предмет", "предмету", "дисциплина", "дисциплине")
        or any(s == slot for s in prior)
    )


def consistent(slots, sources, tokens, vocab, prior):
    remaining = set()
    for slot in slots:
        name = slot["name"]
        if name in remaining or sources.get(name) != "set":
            return False
        words = [t for t in tokens if slot["start"] <= t.start < slot["end"]]
        if name == "subject" and not plausible_subject(slot, tokens, vocab, prior):
            return False
        if name == "group" and not any("0" in w.key for w in words):
            return False
        remaining.add(name)
    return remaining == {k for k in FIELDS if sources[k] == "set"}


def resolve(previous, tracker, tokens, history):
    if (
        len(previous["actions"]) != 1
        or previous.get("conflict")
        or previous.get("relation") in ("detail", "repair")
    ):
        return previous
    before = previous["actions"][0]
    original = {s["name"] for s in before["slots"]}
    if before["intent"] not in ("schedule", "next_lesson", "unknown") or original - set(FIELDS):
        return previous
    words = [t.key for t in tokens]
    if set(words) & {
        "либо",
        "или",
        "нет",
        "не",
        "отмени",
        "измени",
        "запиши",
        "добавь",
        "перенеси",
        "напоминай",
        "напомни",
        "поставь",
        "подпиши",
        "реши",
        "решить",
        "сделай",
        "подготовь",
        "домашку",
        "задание",
        "курсовую",
        "контрольную",
        "преподает",
        "ведет",
    }:
        return previous
    if not history and len(tokens) < 2:
        return previous
    turn = tracker.predict(tokens, history)
    mode, topic, fields = turn["mode"], turn["question"], turn["tracking"]
    score = min(turn["confidence"], turn["question_confidence"])
    if mode == "pass" or score < 0.78 or not topic:
        return previous
    slots = turn["actions"][0]["slots"]
    if not consistent(slots, fields, tokens, tracker.vocab, before["slots"]):
        return previous
    if any(fields[k] != "set" for k in original & {"group", "date"}):
        return previous
    if topic in ("gaps", "lunch") and fields["subject"] != "reset":
        return previous
    if topic in ("next", "current") and fields["date"] != "reset":
        return previous
    back = "back" in fields.values()
    if back:
        if (
            not history
            or score < 0.88
            or not any(
                w.startswith(("верн", "прошл", "назад", "предыдущ", "прежн", "обратно", "стар", "раньше"))
                for w in words
            )
        ):
            return previous
        cues = {
            "group": ("групп",),
            "subject": ("предмет", "дисциплин"),
            "date": ("дат", "день", "дню", "числ"),
        }
        explicit = {k for k in FIELDS if any(w.startswith(cues[k]) for w in words)}
        if not any(fields[k] == "back" for k in explicit):
            return previous
        fields = {k: "keep" if v == "back" and k not in explicit else v for k, v in fields.items()}
    if previous.get("relation") == "recall" and not back:
        return previous
    if not history:
        if (
            fields["subject"] != "set"
            or mode != "request"
            or score < 0.9
            or before["intent"] == "unknown"
            and not set(words) & {"пары", "пар", "пара", "расписание", "занятия", "занятий"}
        ):
            return previous
        fields = {k: "set" if v == "set" else "reset" for k, v in fields.items()}
    elif not history.subject_active and fields["subject"] != "set" and not back:
        referred = set(words) & {
            "им",
            "они",
            "ними",
            "них",
            "ребятам",
            "ребята",
            "ребят",
            "их",
            "там",
            "аналогично",
        }
        carry_group = (
            history.group_active and fields["group"] == "keep" and (referred or fields["date"] == "set")
        )
        carry_date = history.other_day and fields["date"] == "keep" and fields["group"] == "set"
        if (
            not (carry_group or carry_date)
            or score < 0.9
            or before["intent"] == "unknown"
            or previous.get("relation") not in (None, "new")
            or previous.get("question") != topic
        ):
            return previous
    if fields["subject"] == "keep" and history and not history.subject_active:
        fields["subject"] = "reset"
    if mode == "carry" and not slots and not back and all(v == "keep" for v in fields.values()):
        return previous
    result = {
        "schema": previous["schema"],
        "version": previous["version"],
        "actions": turn["actions"],
        "tracking": fields,
        "question": topic,
        "confidence": turn["confidence"],
        "question_confidence": turn["question_confidence"],
    }
    if history:
        result["relation"] = "carry" if mode == "carry" else "follow"
    return result
