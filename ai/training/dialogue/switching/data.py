import random
from dataclasses import replace

from ai.dialogue import LIMIT, History
from ai.training.corpus import bank, normalized
from ai.training.dialogue.history.rollout import held_out
from ai.training.dialogue.opening.data import COURSES
from ai.training.dialogue.replay.data import State
from ai.training.dialogue.subjects.data import EXPLICIT, RETAIN, VALID, make

CARRY = ("same", "swap")


def sequence(rng):
    pick = rng.choice
    yield pick(EXPLICIT)
    for i in range(3):
        yield pick(RETAIN)
        yield pick((*EXPLICIT, "swap", "swap"))
        if i == 1:
            yield "ask"
        yield pick(RETAIN)
        if i == 2 or rng.random() < 0.48:
            yield pick(("total", "all"))
            yield pick(EXPLICIT)
        else:
            yield pick(("swap", *RETAIN))
    yield pick(RETAIN)
    yield "pass"


def generate(seed, count, exclude, forms, courses):
    rng = random.Random(seed)
    for _ in range(count):
        chain, state = [], State()
        for op in list(sequence(rng)):
            anchored = not state.group or op not in ("pass", "ask") and rng.random() < 0.38
            for _ in range(500):
                item = make(rng, forms, courses, op, state)
                if anchored and (item.expected.group == state.group or item.sources["date"] != "set"):
                    continue
                if normalized(item.example.text) not in exclude:
                    break
            else:
                raise ValueError(f"exhausted {op}")
            if item.sources:
                item = replace(item, sources=dict(item.sources, topic="keep" if op in CARRY else "set"))
            chain.append(item)
            state = item.expected
        yield chain


def build(seed, size, validation):
    excluded = held_out()
    dev = list(generate(seed + 1, validation, excluded, bank("planning/switching_dev"), VALID))
    excluded.update(normalized(t.example.text) for c in dev for t in c)
    train = list(generate(seed, size, excluded, bank("planning/switching"), COURSES))
    hard = bank("planning/switching")
    hard.update(bank("planning/switching_contrasts"))
    train.extend(generate(seed + 2, size // 4, excluded, hard, COURSES))
    return train, dev


def memory(trail):
    if not trail:
        return History()
    last = trail[0]
    changes = tuple(
        int(s.group != last.group)
        + 2 * (s.date != last.date)
        + 4 * bool(s.subject and s.subject != last.subject)
        for s in trail
    )
    return History(
        last=last.topic,
        previous=trail[1].topic if len(trail) > 1 else "",
        topics=tuple(s.topic for s in trail),
        changes=changes,
        group_active=bool(last.group),
        subject_active=bool(last.subject),
        other_day=last.date != 0,
        selected=last.topic in ("first", "last"),
    )


def samples(chains, noise=None):
    for chain in chains:
        trail = []
        for turn in chain:
            if trail:
                yield turn.sample(memory(trail))
                if noise and len(trail) >= 2 and noise.random() < 0.32:
                    stale = noise.choice(trail[1:])
                    changed = replace(trail[0], group=stale.group, date=stale.date, topic=stale.topic)
                    if turn.mode != "retain" and noise.random() < 0.5:
                        changed = replace(changed, subject=stale.subject)
                    yield turn.sample(memory([changed, *trail[1:]]))
            if turn.mode not in ("ask", "pass") and (not trail or trail[0] != turn.expected):
                trail.insert(0, turn.expected)
                del trail[LIMIT:]
