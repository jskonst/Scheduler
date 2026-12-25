import random
from collections import Counter
from dataclasses import replace

from ai.dialogue import BREAKS, LESSON, LIMIT, LIVE, focus
from ai.training.corpus import DIALOGUE_DATA, lines, normalized
from ai.training.dialogue.history.rollout import Tutor, canonical, prediction
from ai.training.dialogue.history.sequences import advance, state


class Conversation(Tutor):
    def __init__(self, rng, training):
        super().__init__(rng, training)
        self.patterns = []
        for line in lines(DIALOGUE_DATA / "tracking" / "trajectory.txt"):
            mode, topic, text = line.split(" ", 2)
            if mode not in (*focus.MODES, "duration"):
                raise ValueError(line)
            self.patterns.append((mode, topic, text))

    def prompt(self, frames):
        if not frames or not self.training or self.rng.random() < 0.24:
            return super().prompt(frames)
        h = state(frames)
        choices = ["follow"] * 5 + ["carry"] * 3 + ["repair", "pass", "pass", "own"]
        if h.last in BREAKS:
            choices += ["duration"] * 5
        if h.last in LESSON:
            choices += ["detail"] * 4
        if len(set(h.topics)) > 1:
            choices += ["recall"] * 4
        kind = self.choose(choices)
        options = [
            (mode, topic, text)
            for mode, topic, text in self.patterns
            if mode == kind
            and (mode != "follow" or topic != h.last)
            and (mode in ("follow", "pass") or h.last not in LIVE or "{date}" not in text)
            and (
                mode != "repair"
                or any("{" + k + "}" in text and getattr(frames[0], k) for k in ("group", "date", "minutes"))
            )
        ]
        if not options:
            return super().prompt(frames)
        mode, topic, text = self.choose(options)
        values = {k: self.choose(pool, getattr(frames[0], k)) for k, pool in self.values.items()}
        reference = 0
        if mode == "recall":
            topic = self.choose(list(dict.fromkeys(h.topics)), h.last)
            reference = h.topics.index(topic) + 1
            text = text.replace("@", self.choose(self.topics[topic, "about"]))
        if mode == "repair":
            key = next(k for k in values if "{" + k + "}" in text)
            values["scope"] = getattr(frames[0], key)
        if self.rng.random() < 0.44:
            text = (
                self.choose(("стоп ", "блин ", "ну ", "а ", "тогда ", "давай ", "ок ", "слушай ", "так "))
                + text
            )
        if self.rng.random() < 0.36:
            text += self.choose(
                (" пж", " всё же", " теперь", " пожалуйста", " лучше", " ну", " тогда", " плиз")
            )
        step = self.example(
            h, "carry" if mode == "duration" else mode, h.last if topic == "*" else topic, text, values
        )
        return replace(step, reference=reference)


def label(step, actual):
    h = state(actual)
    if not actual:
        return None
    target = step.example.question
    if step.mode in ("detail", "repair", "own", "carry") and target != h.last:
        return None
    if step.mode == "recall":
        if target not in h.topics:
            return None
        return replace(step, history=h, reference=h.topics.index(target) + 1)
    return replace(step, history=h)


def observed(parsed, text, actual):
    if parsed.get("conflict"):
        return None
    result = prediction(parsed, text, actual)
    if result and parsed.get("relation") == "repair":
        if not actual:
            return None
        slots = {s["name"]: text[s["start"] : s["end"]] for s in parsed["actions"][0]["slots"]}
        if "scope" in slots:
            names = slots.keys() - {"scope"}
            if len(names) != 1 or normalized(getattr(actual[0], next(iter(names)))) != normalized(
                slots["scope"]
            ):
                return None
    return canonical(result)


def next_prompt(tutor, intended, actual, retry, held):
    correct = retry and tutor.rng.random() < 0.58
    for attempt in range(120):
        if correct and attempt < 36:
            step = tutor.fix(actual, retry)
            expected = actual.copy()
            advance(step, expected)
            if canonical(expected[0]) != retry:
                continue
        else:
            step = tutor.prompt(intended)
        if normalized(step.example.text) not in held:
            break
    else:
        raise ValueError("could not generate disjoint dialogue")
    if correct and attempt < 36:
        intended.insert(0, retry)
    else:
        advance(step, intended)
    del intended[LIMIT:]
    return step


def play(model, chain, stats, rows=None, tutor=None, held=None):
    actual, intended = [], []
    retry = None
    streak = 0
    complete = True
    for step in chain:
        if tutor:
            step = next_prompt(tutor, intended, actual, retry, held)
        else:
            advance(step, intended)
            del intended[LIMIT:]
        target = canonical(intended[0]) if step.mode != "pass" else None
        sample = label(step, actual)
        if sample and rows is not None:
            rows.append(sample)
            if streak:
                stats["after_error_examples"] += 1
                rows.append(sample)
        text = step.example.text
        parsed = model.parse(text, history=state(actual) if actual else None)
        got = observed(parsed, text, actual)
        hit = got == target
        stats["turns"] += 1
        stats["correct"] += int(hit)
        stats["false_continuations"] += int(not hit and target is None)
        if streak and target is not None:
            stats["after_error"] += 1
            stats["recovered"] += int(hit)
        streak = 0 if hit else streak + 1
        complete &= hit
        if got is not None:
            actual.insert(0, got)
            del actual[LIMIT:]
        retry = target if not hit else None
    stats["complete"] += int(complete)
    stats["chains"] += 1


def collect(model, seed, count, held):
    tutor = Conversation(random.Random(seed), True)
    stats, rows = Counter(), []
    for i in range(count):
        play(model, range(10 + i % 6), stats, rows, tutor, held)
    return rows, stats


def evaluate(model, chains):
    stats = Counter()
    for chain in chains:
        play(model, chain, stats)
    return stats
