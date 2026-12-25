from dataclasses import dataclass

from ai.model import features, network
from ai.schema import QUESTIONS, TAGS, decode

MODES = ("pass", "new", "follow", "carry", "detail", "own")
PENDING = ("", "date", "kind", "minutes")
LIMIT = 15
LIVE = {"current", "next"}
LESSON = LIVE | {"first", "last"}
BREAKS = {"lunch", "gaps"}
EVIDENCE = ("", "same_date", "other_date", "same_group", "other_group", "same_minutes", "other_minutes")


@dataclass(frozen=True)
class History:
    last: str = ""
    previous: str = ""
    pending: str = ""
    selected: bool = False
    duration: bool = False
    topics: tuple[str, ...] = ()
    evidence: str = ""
    group_active: bool = False
    subject_active: bool = False
    other_day: bool = False
    changes: tuple[int, ...] = ()
    path: tuple[int, ...] = ()

    def __post_init__(self):
        if (
            self.last not in ("", *QUESTIONS)
            or self.previous not in ("", *QUESTIONS)
            or self.evidence not in EVIDENCE
            or self.evidence
            and not self.last
            or self.pending not in PENDING
            or type(self.selected) is not bool
            or type(self.duration) is not bool
            or not isinstance(self.topics, tuple)
            or len(self.topics) > LIMIT
            or any(topic not in QUESTIONS for topic in self.topics)
            or not isinstance(self.changes, tuple)
            or not isinstance(self.path, tuple)
            or self.path
            and (
                len(self.path) != len(self.topics)
                or any(type(v) is not int or not 0 <= v < 4096 for v in self.path)
            )
            or self.changes
            and (
                len(self.changes) != len(self.topics)
                or self.changes[0] != 0
                or any(type(v) is not int or not 0 <= v < 8 for v in self.changes)
            )
            or self.topics
            and self.topics[0] != self.last
            or len(self.topics) > 1
            and self.topics[1] != self.previous
            or any(type(v) is not bool for v in (self.group_active, self.subject_active, self.other_day))
            or not self.last
            and (
                self.previous
                or self.pending
                or self.selected
                or self.duration
                or self.group_active
                or self.subject_active
                or self.other_day
            )
        ):
            raise ValueError("invalid dialogue state")

    def codes(self):
        return (
            "last:" + self.last,
            "previous:" + self.previous,
            "pending:" + self.pending,
            "selected:" + str(self.selected),
            "duration:" + str(self.duration),
        )


def vocabulary(examples):
    vocab = features.vocabulary(examples)
    for prefix, values in (
        ("last", ("", *QUESTIONS)),
        ("previous", ("", *QUESTIONS)),
        ("pending", PENDING),
        ("selected", (True, False)),
        ("duration", (True, False)),
    ):
        for value in values:
            vocab[prefix + ":" + str(value)] = len(vocab) + 1
    return vocab


def encode(vocab, tokens, history):
    context = [vocab[term] for term in history.codes()]
    rows = features.encode(vocab, "free", tokens)
    for row in rows:
        row.extend(context)
    return rows


def initialize(size, rng):
    return network.initialize(size, rng, width=32, hidden=32, questions=True, actions=MODES)


class Dialogue:
    modes = MODES

    def __init__(self, params, vocab):
        self.params = params
        self.vocab = vocab

    def predict(self, tokens, history):
        inputs = features.batch([encode(self.vocab, tokens, history)])
        predictions, _ = network.forward(self.params, inputs)
        return self.decode(tokens, predictions)

    def decode(self, tokens, predictions):
        mode, slots, question = predictions
        mode = mode[:, 0].mean(axis=0)
        q = QUESTIONS[int(question[0].argmax())]
        intent = "next_lesson" if q in ("current", "next") else "schedule"
        actions = decode(tokens, [intent] * len(tokens), [TAGS[i] for i in slots[:, 0].argmax(axis=1)])
        return {
            "relation": self.modes[int(mode.argmax())],
            "question": q,
            "actions": actions,
            "confidence": float(min(mode.max(), slots.max(axis=-1).min())),
            "question_confidence": float(question.max()),
        }


def needs_support(tokens, history, base):
    if any(base.get(key) for key in ("audit", "origin", "review", "conflict", "recovery", "recall")):
        return False
    if history and history.pending:
        return False
    intents = {a["intent"] for a in base["actions"]}
    words = {t.key for t in tokens}
    slots = [s for a in base["actions"] for s in a["slots"]]
    missing_group = not any(s["name"] == "group" for s in slots) and any(
        "0" in w and ("-" in w or "/" in w) for w in words
    )
    if missing_group and "по" in words and intents <= {"teacher", "schedule", "unknown"}:
        return True
    if not history or not history.last:
        return (
            intents <= {"schedule", "next_lesson"}
            and (base["confidence"] < 0.7 or any(s["name"] == "date" for s in slots))
            or intents == {"unknown"}
            and any(w.startswith(("занят", "пара", "лекци", "распис")) for w in words)
        )
    if intents <= {"schedule", "next_lesson", "unknown"}:
        return (
            missing_group
            or base["confidence"] < 0.7
            or base.get("question_confidence", 0) < 0.7
            or any(s["name"] == "date" for s in slots)
        )
    if any(
        w.startswith(
            (
                "присыл",
                "рассыл",
                "напомн",
                "измен",
                "отмени",
                "выкл",
                "включ",
                "сохран",
                "запиш",
                "домаш",
                "задани",
                "основн",
                "подпис",
                "зарег",
                "замет",
                "кабинет",
                "аудитор",
                "отправ",
                "преподав",
                "перенес",
                "скача",
                "экспорт",
            )
        )
        for w in words
    ):
        return False
    return base["confidence"] < 0.7 or any(
        w.startswith(
            ("вспом", "верн", "повтор", "ошиб", "извин", "перепут", "вместо", "откат", "запрос", "обратн")
        )
        for w in words
    )


def prefer_reader(tokens, history, base, reference):
    if len(reference["actions"]) != 1 or reference["actions"][0]["intent"] not in ("schedule", "next_lesson"):
        return False
    if reference["confidence"] < 0.7 or reference.get("question_confidence", 0) < 0.7:
        return False
    if any(reference.get(key) for key in ("conflict", "review", "origin", "audit")):
        return False
    slots = reference["actions"][0]["slots"]
    if any(s["name"] not in ("date", "group", "minutes", "subject") for s in slots):
        return False
    current = [s for a in base["actions"] for s in a["slots"]]
    for s in current:
        if s["name"] in ("subject", "group") and not any(
            other["name"] == s["name"] and other["start"] <= s["start"] and other["end"] >= s["end"]
            for other in slots
        ):
            return False
    fields = {s["name"] for s in slots}
    if "group" in fields and not any(s["name"] == "group" for s in current):
        if history and history.last or {"subject", "date"} <= fields:
            return True
    for date in (s for s in slots if s["name"] == "date"):
        for longer in current:
            if longer["name"] == "date" and longer["start"] < date["start"] and longer["end"] == date["end"]:
                extra = [t.key for t in tokens if longer["start"] <= t.start < date["start"]]
                if any(
                    w.startswith(("начн", "откро", "старту", "закон", "кончит", "будет", "времен"))
                    for w in extra
                ):
                    return True
    if not history or not history.last:
        return (
            reference.get("question") == base.get("question")
            and base.get("question_confidence", 0) < 0.7
            and slots == current
            or base["confidence"] < 0.7
            and reference["confidence"] >= 0.9
        )
    if history.subject_active or "subject" in fields:
        return False
    if reference["confidence"] < 0.9:
        return False
    if base["confidence"] < 0.7:
        return True
    if base.get("question_confidence", 0) < 0.7:
        return reference.get("question") == base.get("question") or reference.get("relation") in (
            "carry",
            "follow",
            "detail",
            "own",
            "repair",
        )
    return False


def combine(base, turn, history):
    confidence = min(turn["question_confidence"], turn["confidence"])
    if confidence < 0.7 or turn["relation"] == "pass":
        return base
    original = [slot for a in base["actions"] for slot in a["slots"]]
    action = turn["actions"][0]
    slots = action["slots"]
    if any(s["name"] not in ("date", "group", "minutes") for s in slots):
        return base
    if not history:
        if turn["relation"] != "new" or turn["question_confidence"] < 0.95 or slots != original:
            return base
        if len(base["actions"]) > 1:
            if confidence < 0.9:
                return base
        elif turn["actions"] != base["actions"]:
            return base
        if confidence < 0.9:
            return {**base, "question": turn["question"], "question_confidence": turn["question_confidence"]}
        return {**base, **{k: v for k, v in turn.items() if k != "relation"}}
    if base["confidence"] >= 0.9:
        intents = {a["intent"] for a in base["actions"]}
        if not intents.intersection({"schedule", "next_lesson"}):
            duration_reply = (
                turn["relation"] == "carry"
                and history.last in ("lunch", "gaps")
                and intents == {"reminder"}
                and any(s["name"] == "minutes" for s in slots)
            )
            clarification = intents == {"unknown"} and turn["relation"] in ("carry", "own", "detail")
            if not (duration_reply or clarification):
                return base
    if turn["relation"] in ("carry", "own", "detail") and turn["question"] != history.last:
        return base
    if turn["relation"] == "detail" and not history.selected:
        return base
    if any(s["name"] not in ("group", "minutes", "date") for s in original):
        return base
    if any(s["name"] == "group" and s not in slots for s in original):
        return base
    dates = [s for s in original if s["name"] == "date"]
    if len(dates) == 1:
        date = dates[0]
        slots = [
            date if s["name"] == "date" and s["start"] < date["start"] and s["end"] == date["end"] else s
            for s in slots
        ]
    return {**base, **turn, "actions": [{**action, "slots": slots}]}
