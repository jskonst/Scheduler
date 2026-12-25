import random
from dataclasses import dataclass, replace

from ai.dialogue import LIMIT, LIVE, History
from ai.dialogue.tracking import FIELDS
from ai.schema import QUESTIONS
from ai.training.corpus import DIALOGUE_DATA, annotate, augment, lines, normalized
from ai.training.dialogue.history.rollout import held_out
from ai.training.dialogue.tracking.data import Sample, patterns, values


@dataclass(frozen=True)
class RankedSample(Sample):
    index: int
    selector: str


@dataclass(frozen=True)
class Frame:
    topic: str
    state: tuple[str, str, str]


def context(frames):
    if not frames:
        return History()
    topics = tuple(f.topic for f in frames)
    current = frames[0].state
    changes = tuple(sum(1 << i for i, v in enumerate(f.state) if v and current[i] != v) for f in frames)
    return History(
        last=topics[0],
        previous=topics[1] if len(topics) > 1 else "",
        topics=topics,
        changes=changes,
        group_active=bool(current[0]),
        other_day=current[1] != "сегодня",
        subject_active=bool(current[2]),
        selected=topics[0] in ("first", "last", *LIVE),
    )


def templates(training):
    bank = patterns(training)
    for line in lines(DIALOGUE_DATA / "tracking" / ("ranking.txt" if training else "ranking_dev.txt")):
        topic, spec, text = line.split(" ", 2)
        if topic in ("recent", "earliest", "previous", "start"):
            bucket = "restore"
        elif topic == "pass":
            bucket = "pass"
        elif "b" in spec:
            bucket = "back"
        elif "{subject" in text:
            bucket = "explicit"
        elif spec.endswith("k"):
            bucket = "continue"
        elif topic in (*QUESTIONS, "carry"):
            bucket = "general"
        else:
            raise ValueError(line)
        bank[bucket].append((topic, spec, text))
    aliases = {}
    for line in lines(DIALOGUE_DATA / "tracking" / "ranking_topics.txt"):
        topic, names = line.split(" ", 1)
        aliases[topic] = names.split("|")[:-1] if training else names.split("|")[-1:]
    return bank, aliases


def select(rng, bank, aliases, history):
    choices = ["general"] * 3 + ["subject"] * 3 + ["explicit"] * 2 + ["pass"]
    if history.last:
        choices += ["carry"] * 2
        if history.subject_active:
            choices += ["continue"] * 6 + ["pronoun"]
    if len(history.topics) > 1:
        choices += ["restore"] * 5 + ["back"] * 3
    bucket = rng.choice(choices)
    topic, spec, text = rng.choice(bank[bucket])
    if bucket == "restore":
        if topic == "start":
            index = len(history.topics) - 1
        elif topic == "previous":
            index = 1
        else:
            options = list(dict.fromkeys(history.topics))
            repeated = [v for v in options if history.topics.count(v) > 1]
            target = rng.choice(repeated if repeated and rng.random() < 0.72 else options)
            text = text.replace("@", rng.choice(aliases[target]))
            index = (
                history.topics.index(target)
                if topic == "recent"
                else len(history.topics) - 1 - history.topics[::-1].index(target)
            )
        return "restore", history.topics[index], spec, text, index, topic
    if topic == "carry" and not history.last:
        return None
    if (
        bucket == "carry"
        and not history.subject_active
        and any(x in text for x in ("предмет", "по ней", "по нему", "дисциплин", "она ", " её "))
    ):
        return None
    if history.last in (*LIVE, "lunch", "gaps") and topic == "carry" and "{subject" in text:
        return None
    index = 0
    if "b" in spec:
        if spec.count("b") != 1:
            return None
        index = next((i for i, mask in enumerate(history.changes) if mask & (1 << spec.index("b"))), -1)
        if index < 0:
            return None
    mode = topic if topic in ("pass", "carry") else "request"
    return mode, history.last if mode == "carry" else topic, spec, text, index, "back" if index else "current"


def generate(seed, count, training, excluded):
    rng = random.Random(seed)
    bank, aliases = templates(training)
    pool = values(training)
    rows = []
    for chain in range(count):
        frames = []
        for _ in range(8 + chain % 8):
            history = context(frames)
            for attempt in range(200):
                choice = select(rng, bank, aliases, history)
                if choice is None:
                    continue
                mode, topic, spec, text, index, selector = choice
                if training and rng.random() < 0.37:
                    text = (
                        rng.choice(
                            ("ещё ", "слушай ", "давай ", "а ", "и ", "лучше ", "можешь ", "так ", "тогда ")
                        )
                        + text
                    )
                if training and rng.random() < 0.31:
                    text += rng.choice(
                        (" ещё раз", " плиз", " пж", " тогда", " пожалуйста", " заодно", " мне")
                    )
                bindings = {k: rng.choice(v) for k, v in pool.items() if "{" + k + "}" in text}
                if training and frames and "group" in bindings and rng.random() < 0.32:
                    name = frames[0].state[0]
                    if name and len(name) >= 2 and name[-2:].isdigit() and name[-2] != name[-1]:
                        bindings["group"] = name[:-2] + name[-1] + name[-2]
                intent = (
                    "unknown"
                    if mode == "pass"
                    else ("next_lesson." if topic in LIVE else "schedule.") + topic
                )
                row = annotate("free " + intent + " " + text, bindings)
                if training:
                    row = augment(row, rng, rng.choice((0, 0, 1, 3, 8, 0)))
                if normalized(row.text) not in excluded:
                    break
            else:
                raise ValueError("unable to sample a held-out-safe turn")
            sources = {}
            empty = ("", "сегодня", "")
            state = frames[0].state if frames else empty
            next_state = []
            for i, (name, op) in enumerate(zip(FIELDS, spec, strict=True)):
                value = next((v for k, v in bindings.items() if k.split(".")[0] == name), "")
                source = "set" if value else dict(k="keep", r="reset", b="back")[op]
                if not frames and source == "keep":
                    source = "reset"
                sources[name] = source
                if mode == "restore" or source == "back":
                    next_state.append(frames[index].state[i])
                else:
                    next_state.append(dict(set=value, reset=empty[i], keep=state[i])[source])
            rows.append(RankedSample(history, mode, row, sources, index, selector))
            if mode != "pass":
                frames = [Frame(topic, tuple(next_state)), *frames[: LIMIT - 1]]
    return rows


def contrast(rows, seed):
    rng = random.Random(seed)
    alternatives = []
    for row in rows:
        h = row.history
        if row.selector not in ("earliest", "recent", "back") or len(h.topics) < 3:
            continue
        order = list(range(1, len(h.topics)))
        for _ in range(5):
            rng.shuffle(order)
            topics = (h.last, *(h.topics[i] for i in order))
            changes = (0, *(h.changes[i] for i in order))
            if row.selector == "back":
                bit = next(i for i, field in enumerate(FIELDS) if row.sources[field] == "back")
                index = next(i for i, mask in enumerate(changes) if mask & (1 << bit))
            elif row.selector == "recent":
                index = topics.index(row.example.question)
            else:
                index = len(topics) - 1 - topics[::-1].index(row.example.question)
            if index != row.index:
                state = replace(h, previous=topics[1], topics=topics, changes=changes)
                alternatives.append(replace(row, history=state, index=index))
                break
    return alternatives


def build(seed, chains, validation):
    excluded = held_out()
    dev = generate(seed + 1, validation, False, excluded)
    excluded.update(normalized(r.example.text) for r in dev)
    return generate(seed, chains, True, excluded), dev
