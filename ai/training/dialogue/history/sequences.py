import json
import random
import re
from collections import defaultdict
from dataclasses import dataclass

from ai.dialogue import BREAKS, LESSON, LIVE, History
from ai.schema import decode
from ai.training.corpus import DATA, DIALOGUE_DATA, DIALOGUE_TESTS, annotate, augment, lines, normalized
from ai.training.dialogue.history.data import Turn, reserved_texts, templates


@dataclass(frozen=True)
class Step(Turn):
    reference: int = 0


@dataclass(frozen=True)
class Frame:
    topic: str
    group: str = ""
    date: str = "сегодня"
    minutes: str = ""


def advance(step, frames):
    if step.mode == "pass":
        return
    row = step.example
    topic = row.question
    prior = frames[step.reference - 1] if step.reference else frames[0] if frames else Frame(topic)
    if step.mode == "new":
        prior = Frame(topic)
    slots = {
        s["name"]: row.text[s["start"] : s["end"]]
        for s in decode(row.tokens, row.intents, row.tags)[0]["slots"]
    }
    group = (
        ""
        if step.mode == "own" or step.mode == "follow" and re.search(r"\bу меня\b", row.text.lower())
        else prior.group
    )
    date = "сегодня" if topic in LIVE else prior.date
    minutes = prior.minutes if step.mode != "follow" and topic in BREAKS else ""
    frames.insert(
        0, Frame(topic, slots.get("group", group), slots.get("date", date), slots.get("minutes", minutes))
    )


def state(frames):
    if not frames:
        return History()
    latest = frames[0]
    topics = tuple(f.topic for f in frames)
    pending = "minutes" if latest.topic == "lunch" and not latest.minutes else ""
    return History(
        latest.topic,
        topics[1] if len(topics) > 1 else "",
        pending,
        latest.topic in LESSON,
        bool(latest.minutes),
        topics,
    )


class Generator:
    def __init__(self, rng, training):
        self.rng = rng
        self.training = training
        self.templates = templates("train.txt" if training else "dev.txt")
        if training:
            for filename in ("continuations.txt", "contrasts.txt"):
                for mode, pairs in templates(filename).items():
                    self.templates[mode].extend(pairs)
        self.extra = defaultdict(list)
        for line in lines(DIALOGUE_DATA / "history" / ("long_train.txt" if training else "long_dev.txt")):
            key, text = line.split(" ", 1)
            self.extra[key].append(text)
        self.topics = defaultdict(list)
        for line in lines(DIALOGUE_DATA / "history" / "returns.txt"):
            topic, nouns = line.split(" ", 1)
            category = "back" if nouns.startswith(("к ", "ко ")) else "about"
            if nouns.startswith("с:"):
                category, nouns = "again", nouns[2:]
            names = nouns.split("|")
            self.topics[topic, category] = names[:-1] if training else names[-1:]
        values = json.loads((DATA / "values.json").read_text(encoding="utf-8"))
        self.values = {
            "group": values["group"] + [f"{i}/{j}" for i in range(1, 7) for j in (114, 281, 426, 519)],
            "date": values["date.day"][:15]
            + "среда среду четверг понедельник вторник пятница пятницу суббота субботу воскресенье".split()
            + ["на завтра", "на сегодня", "на среду", "на субботу", "на четверг", "для пятницы"],
            "minutes": values["minutes"]
            + ["полчаса", "полчасика", "час", "полтора часа"]
            + [
                a + " " + b
                for a in ("двадцать", "тридцать", "сорок", "пятьдесят")
                for b in ("одна", "две", "три", "четыре", "пять", "шесть", "семь", "восемь", "девять")
            ],
        }

    def generate(self, frames, mode):
        rng = self.rng
        h = state(frames)
        fields = {k: rng.choice(v) for k, v in self.values.items()}
        reference = 0
        if mode == "recall":
            topics = list(dict.fromkeys(h.topics))
            topic = rng.choice(topics[1:])
            reference = h.topics.index(topic) + 1
            category = rng.choice(("back", "about", "about", "again") if self.training else ("back", "about"))
            patterns = self.extra[category]
            if topic in LIVE:
                patterns = [p for p in patterns if "{date}" not in p]
            text = rng.choice(patterns).replace("@", rng.choice(self.topics[topic, category]))
        elif mode == "repair":
            topic = h.last
            options = ["group"]
            if topic not in LIVE:
                options += ["date"] * 2
            if topic in BREAKS:
                options += ["minutes"] * 5
            field = rng.choice(options)
            old = getattr(frames[0], field)
            fields["scope"] = old
            while fields[field] == old:
                fields[field] = rng.choice(self.values[field])
            text = rng.choice([p for p in self.extra[field] if old or "{scope}" not in p])
            if "{scope}" not in text:
                mode = "carry"
        elif mode in ("detail", "pass") and rng.random() < 0.55:
            topic = h.last if mode == "detail" else "-"
            text = rng.choice(self.extra[mode])
            fields["scope"] = rng.choice(self.values["group"])
        else:
            pairs = self.templates[mode]
            if mode in ("carry", "own") and h.last in LIVE:
                pairs = [p for p in pairs if "{date}" not in p[1]]
            if mode in ("follow", "new"):
                pairs = [p for p in pairs if p[0] != h.last]
            topic, text = rng.choice(pairs)
            if topic == "*":
                topic = h.last
            if mode == "duration":
                mode = "carry"
        if fields["minutes"] in ("полчаса", "полчасика", "час", "полтора часа"):
            text = re.sub(r"\{minutes\} (?:минут[ыау]?|мин)\b", "{minutes}", text)
        if fields["date"].startswith(("на ", "в ", "для ")):
            text = re.sub(r"\bна \{date\}", "{date}", text)
        intent = "unknown" if topic == "-" else ("next_lesson." if topic in LIVE else "schedule.") + topic
        row = annotate("free " + intent + " " + text, fields)
        if self.training:
            row = augment(row, rng, rng.choice((0, 0, 1, 2, 3, 8)))
        return Step(h, mode, row, reference)

    def chain(self, length, reserved):
        result, frames = [], []
        for i in range(length):
            if not frames:
                modes = ["new"]
            elif i == 1:
                modes = ["repair"]
            elif i == 2:
                modes = ["follow", "new"]
            elif i == length - 2:
                modes = ["recall"]
            else:
                modes = ["follow"] * 6 + ["new"] * 2 + ["repair"] * 5 + ["pass"] * 4 + ["own"] + ["carry"] * 2
                if len({f.topic for f in frames}) > 1:
                    modes += ["recall"] * 6
                if frames[0].topic in LESSON:
                    modes += ["detail"] * 5
                if frames[0].topic in BREAKS:
                    modes += ["duration"] * 7
            for _ in range(100):
                step = self.generate(frames, self.rng.choice(modes))
                if normalized(step.example.text) not in reserved:
                    break
            else:
                raise ValueError("unable to construct disjoint conversation")
            advance(step, frames)
            result.append(step)
        return result


def build(seed=42, count=6400):
    rng = random.Random(seed)
    held = reserved_texts()
    for test in ("long.tsv", "extended.tsv"):
        held.update(normalized(row.split("\t")[1]) for row in lines(DIALOGUE_TESTS / test))
    dev = Generator(rng, False)
    validation = [dev.chain(8 + i % 8, held) for i in range(96)]
    held.update(normalized(t.example.text) for chain in validation for t in chain)
    train = Generator(rng, True)
    return [train.chain(8 + i % 8, held) for i in range(count)], validation
