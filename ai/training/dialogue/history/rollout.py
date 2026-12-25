import random
import re
from collections import Counter, defaultdict

from ai.dialogue import BREAKS, LESSON, LIMIT, LIVE
from ai.schema import QUESTIONS
from ai.training.corpus import DIALOGUE_DATA, DIALOGUE_TESTS, annotate, augment, lines, normalized
from ai.training.dialogue.history.data import reserved_texts
from ai.training.dialogue.history.sequences import Frame, Generator, Step, advance, state


def held_out():
    held = reserved_texts()
    for path in DIALOGUE_TESTS.glob("*.tsv"):
        held.update(normalized(row.split("\t")[1]) for row in lines(path))
    return held


def canonical(frame):
    if frame is None:
        return None
    return Frame(frame.topic, frame.group.casefold(), frame.date.casefold(), frame.minutes.casefold())


def prediction(result, text, frames):
    if result["confidence"] < 0.7 or len(result["actions"]) != 1:
        return None
    action = result["actions"][0]
    if action["intent"] not in ("schedule", "next_lesson") or result.get("question_confidence", 0) < 0.7:
        return None
    slots = {s["name"]: text[s["start"] : s["end"]] for s in action["slots"]}
    if len(slots) != len(action["slots"]) or not slots.keys() <= {"date", "group", "minutes", "scope"}:
        return None
    mode, q = result.get("relation", "new"), result["question"]
    index = result.get("reference", 1) - 1
    if mode != "new" and not 0 <= index < len(frames):
        return None
    prev = frames[index] if mode != "new" else Frame(q)
    if mode in ("carry", "own", "repair", "detail", "recall") and prev.topic != q:
        return None
    if mode == "recall" and any(f.topic == q for f in frames[:index]):
        return None
    if "minutes" in slots and q not in BREAKS:
        return None
    if "scope" in slots and mode != "repair":
        return None
    group = "" if mode == "own" or re.search(r"\bу меня\b", text.lower()) else prev.group
    date = "сегодня" if q in LIVE else prev.date
    minutes = prev.minutes if q in BREAKS and mode != "follow" else ""
    return Frame(q, slots.get("group", group), slots.get("date", date), slots.get("minutes", minutes))


class Tutor(Generator):
    def __init__(self, rng, training):
        super().__init__(rng, training)
        self.forms = defaultdict(list)
        self.names = {}
        for line in lines(
            DIALOGUE_DATA / "history" / ("recovery_train.txt" if training else "recovery_dev.txt")
        ):
            key, text = line.split(" ", 1)
            if key == "ask":
                q, words = text.split(" ", 1)
                self.names[q] = words.split("|")
            else:
                self.forms[key].append(text)
        self.values["date"] = self.values["date"][:10] + [
            "на завтра",
            "на сегодня",
            "на пятницу",
            "на четверг",
            "на субботу",
            "на среду",
        ]
        self.values["group"] = [s for s in self.values["group"] if " " not in s]
        self.values["minutes"] += [f"{i}" for i in range(11, 58)]
        self.values["minutes"] += [
            a + " " + b
            for a in ("двадцати", "тридцати", "сорока", "пятидесяти")
            for b in ("одной", "двух", "трёх", "четырёх", "пяти", "шести", "семи", "восьми", "девяти")
        ]
        self.values["minutes"] += ["двадцать одну", "тридцать одну", "сорок одну", "полчаса", "полчасика"]

    def choose(self, values, exclude=None):
        return self.rng.choice([v for v in values if v != exclude])

    def example(self, history, mode, topic, text, fields):
        if fields.get("minutes") in ("полчаса", "полчасика", "час", "полтора часа"):
            text = re.sub(r"\{minutes\} (?:минут[ыау]?|мин)\b", "{minutes}", text)
        if fields.get("date", "").startswith(("на ", "в ", "во ")):
            text = re.sub(r"\b(?:на|за) \{date\}", "{date}", text)
        intent = "unknown" if mode == "pass" else ("next_lesson." if topic in LIVE else "schedule.") + topic
        row = annotate("free " + intent + " " + text, fields)
        if self.training:
            row = augment(
                row,
                self.rng,
                self.rng.choice((0, 0, 0, 1, 3, 8, 2)) if not fields else self.rng.choice((0, 0, 1, 8)),
            )
        return Step(history, mode, row)

    def complete(self, h, frame):
        fields = {}
        parts = []
        if frame.group:
            fields["group"] = frame.group
            parts.append(self.choose(["у {group}", "в группе {group}", "для {group}", "у группы {group}"]))
        else:
            parts.append(self.choose(["у меня", "у нас", "у моей группы"]))
        if frame.topic not in LIVE:
            fields["date"] = frame.date
            parts.append("{date}")
        self.rng.shuffle(parts)
        noun = self.choose(self.names[frame.topic])
        if frame.minutes:
            fields["minutes"] = frame.minutes
            noun = ("окно" if frame.topic == "gaps" else "обед") + " на {minutes} минут"
        text = self.choose(self.forms["full"]).replace("#", " ".join(parts)).replace("@", noun)
        return self.example(h, "new", frame.topic, text, fields)

    def focus(self, h, topic, minutes=""):
        if minutes:
            return self.example(h, "follow", topic, self.choose(self.forms[topic]), {"minutes": minutes})
        decoy = h.last if h.last != topic else self.choose(QUESTIONS, topic)
        text = self.choose(self.forms["focus"]).replace("@", self.choose(self.names[topic]))
        return self.example(h, "follow", topic, text.replace("~", self.choose(self.names[decoy])), {})

    def change(self, h, prev, name, value):
        old = getattr(prev, name)
        forms = [p for p in self.forms[name] if old or "{scope}" not in p]
        text = self.choose(forms)
        return self.example(
            h, "repair" if "{scope}" in text else "carry", h.last, text, {name: value, "scope": old}
        )

    def fix(self, frames, target):
        h = state(frames)
        if frames:
            prev = frames[0]
            if prev.group == target.group and prev.date == target.date and prev.topic != target.topic:
                return self.focus(h, target.topic, target.minutes)
            if prev.topic == target.topic:
                changed = [k for k in ("minutes", "date", "group") if getattr(prev, k) != getattr(target, k)]
                if len(changed) == 1 and getattr(target, changed[0]):
                    return self.change(h, prev, changed[0], getattr(target, changed[0]))
        return self.complete(h, target)

    def prompt(self, frames):
        h = state(frames)
        if not frames:
            return self.generate(frames, "new")
        choices = ["focus"] * 7 + ["group"] * 3 + ["negative"] * 3 + ["full"] * 2 + ["follow"] * 2
        if h.last in LESSON:
            choices += ["detail"] * 8
        if h.last not in LIVE:
            choices += ["date"] * 4
        if h.last in BREAKS:
            choices += ["minutes"] * 9
        if len(set(h.topics)) > 1:
            choices += ["recall"] * 4
        key = self.choose(choices)
        if key == "negative":
            fields = {k: self.choose(v) for k, v in self.values.items()}
            return self.example(h, "pass", "", self.choose(self.forms[key]), fields)
        if key == "detail":
            return self.example(h, "detail", h.last, self.choose(self.forms[key]), {})
        if key in ("group", "minutes", "date"):
            value = self.choose(self.values[key], getattr(frames[0], key))
            if key == "minutes" and self.rng.random() < 0.35:
                return self.focus(h, h.last, value)
            return self.change(h, frames[0], key, value)
        if key == "focus":
            topic = self.choose(QUESTIONS, h.last)
            minutes = (
                self.choose(self.values["minutes"]) if topic in BREAKS and self.rng.random() < 0.4 else ""
            )
            return self.focus(h, topic, minutes)
        if key == "full":
            topic = self.choose(QUESTIONS)
            return self.complete(
                h, Frame(topic, self.choose(self.values["group"]), self.choose(self.values["date"]))
            )
        return self.generate(frames, key)


def collect(model, count, seed, reserved, training=True):
    tutor = Tutor(random.Random(seed), training)
    stats = Counter()
    samples = []
    for i in range(count):
        frames = []
        retry = None
        for _ in range(8 + i % 8):
            for attempt in range(60):
                correction = retry is not None and attempt < 30
                step = tutor.fix(frames, retry) if correction else tutor.prompt(frames)
                if normalized(step.example.text) not in reserved:
                    break
            else:
                raise ValueError("unable to generate disjoint prompts")
            expected = frames.copy()
            advance(step, expected)
            target = canonical(expected[0]) if step.mode != "pass" else None
            if correction and target != retry:
                raise ValueError((step, target, retry))
            history = step.history if frames else None
            parsed = model.parse(step.example.text, history=history)
            observed = canonical(prediction(parsed, step.example.text, frames))
            if history:
                samples.append(step)
                stats["contextual"] += 1
            if correction:
                stats["reprompts"] += 1
                stats["with_history"] += int(bool(history))
                stats["recovered"] += int(observed == target)
            if observed is not None:
                frames.insert(0, observed)
                del frames[LIMIT:]
            stats["turns"] += 1
            stats["mismatches"] += int(observed != target)
            retry = target if not correction and observed != target else None
    return samples, dict(stats)
