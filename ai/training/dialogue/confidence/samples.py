import random
from collections import defaultdict
from dataclasses import dataclass, replace

from ai.dialogue import BREAKS, LESSON, LIMIT, LIVE
from ai.schema import QUESTIONS, decode
from ai.training.corpus import DIALOGUE_DATA, lines, normalized
from ai.training.dialogue.history.rollout import Tutor, canonical, held_out, prediction
from ai.training.dialogue.history.sequences import Frame, Step, advance, state

NOUNS = {
    "day": ("всю сетку пар", "расписание", "весь день", "список занятий"),
    "first": ("когда приходить на первую", "начало", "первое занятие", "первую пару"),
    "last": ("конец", "когда освободимся", "последнюю пару", "окончание занятий"),
    "span": ("во сколько приходить и уходить", "начало и конец дня", "с какого по какое время учатся"),
    "count": ("число пар", "сколько занятий", "количество", "сколько всего по счёту"),
    "gaps": ("окна", "перерывы", "свободное время"),
    "lunch": ("обед", "когда можно поесть", "перерыв на обед"),
}


@dataclass(frozen=True)
class Sample:
    frames: tuple[Frame, ...]
    turn: Step
    label: str

    def correct(self, result):
        if self.label != "direct":
            return False
        t = self.turn
        if t.mode == "detail" and result.get("relation") != "detail":
            return False
        updated = list(self.frames)
        advance(t, updated)
        actual = prediction(result, t.example.text, self.frames)
        if actual and updated[0].date != actual.date:
            actual = replace(actual, date=actual.date.removeprefix("на "))
            updated[0] = replace(updated[0], date=updated[0].date.removeprefix("на "))
        return canonical(actual) == canonical(updated[0])


def generate(seed, count, split, exclude):
    rng = random.Random(seed)
    pick = rng.choice
    train = split == "train"
    tutor = Tutor(rng, train)
    patterns = defaultdict(list)
    for line in lines(DIALOGUE_DATA / "confidence" / ("judge_" + split + ".txt")):
        k, phrase = line.split(" ", 1)
        patterns[k].append(phrase)
    tutor.values["group"] += [f"{i}/{n}" for i in range(1, 7) for n in range(301, 332)]
    tutor.values["group"] += [
        f"{prefix}-{i}" for prefix in ("ВТ", "БХ", "ЛП", "АИ", "МС") for i in range(21, 48)
    ]
    tutor.values["date"] = [
        "завтра",
        "послезавтра",
        "сегодня",
        "в понедельник",
        "во вторник",
        "в среду",
        "в четверг",
        "в пятницу",
        "в субботу",
        "в воскресенье",
    ]
    tutor.values["minutes"] = [str(n) for n in range(11, 76)] + [
        "полчаса",
        "час",
        "сорок",
        "двадцать пять",
        "тридцать",
        "сорок пять",
        "пятьдесят",
    ]
    categories = [*patterns, "regular", "recall", "repair"]
    weights = [
        (
            6
            if k.startswith("ask.")
            else (
                3
                if k.startswith("same.")
                else {"topic": 9, "outside": 8, "detail": 5, "regular": 19, "recall": 8, "repair": 9}.get(
                    k, 5
                )
            )
        )
        for k in categories
    ]
    rows = []
    for _ in range(count * 12):
        if len(rows) == count:
            return rows
        key = rng.choices(categories, weights)[0]
        action, _, field = key.partition(".")
        topic = pick(
            sorted(BREAKS)
            if field == "minutes"
            else (
                sorted(LESSON)
                if key == "detail"
                else [q for q in QUESTIONS if q not in LIVE or field != "date" and action != "same"]
            )
        )
        group = pick(tutor.values["group"]) if field == "group" or rng.random() < 0.72 else ""
        length = (
            pick(tutor.values["minutes"])
            if topic in BREAKS and (field == "minutes" or rng.random() < 0.7)
            else ""
        )
        old = Frame(topic, group, "сегодня" if topic in LIVE else pick(tutor.values["date"]), length)
        frames = [
            old,
            Frame(tutor.choose(QUESTIONS, topic), pick(tutor.values["group"]), pick(tutor.values["date"])),
        ]
        frames.extend(
            Frame(pick(QUESTIONS), pick(tutor.values["group"]), pick(tutor.values["date"]))
            for _ in range(rng.randrange(LIMIT - 1))
        )
        h = state(frames)
        label = "direct"
        if key in ("regular", "recall", "repair"):
            if key == "regular":
                turn = tutor.prompt(frames)
            else:
                turn = tutor.generate(frames, key)
            if turn.mode == "pass":
                label = "outside"
        else:
            fields = {}
            for name, options in tutor.values.items():
                fields[name] = tutor.choose(options, getattr(old, name))
                fields[name + ".second"] = tutor.choose(options, fields[name])
            mode = "carry"
            if action == "ask":
                label = field
            elif action == "same":
                if rng.random() < 0.5:
                    fields[field] = getattr(old, field)
                else:
                    label = field
            elif key == "topic":
                mode = "follow"
                topic = tutor.choose(list(NOUNS), topic)
            elif key == "detail":
                mode = "detail"
            elif key == "outside":
                label = "outside"
                mode = "pass"
            text = pick(patterns[key])
            if "@" in text:
                first = topic if key == "topic" else pick(list(NOUNS))
                second = tutor.choose(list(NOUNS), first)
                text = text.replace("@", pick(NOUNS[first])).replace("~", pick(NOUNS[second]))
            if rng.random() < 0.52:
                text = (
                    pick(
                        (
                            "а ",
                            "тогда ",
                            "хмм ",
                            "ну ",
                            "минуточку, ",
                            "ой ",
                            "только ",
                            "можно ",
                            "слушай, ",
                            "кстати ",
                            "я думаю ",
                            "ещё раз, ",
                            "нет, ",
                            "смотри ",
                            "подожди ",
                            "так ",
                        )
                    )
                    + text
                )
            if rng.random() < 0.53:
                text += pick(
                    (
                        " у них",
                        " кажется",
                        " пожалуйста",
                        " если можно",
                        " для меня",
                        " тогда",
                        " точно",
                        " в общем",
                        " наверное",
                        " посмотри",
                        " теперь",
                        " на самом деле",
                        " проверь",
                        " ещё раз",
                    )
                )
            turn = tutor.example(h, mode, topic, text, fields)
        if normalized(turn.example.text) in exclude:
            continue
        slots = decode(turn.tokens, turn.example.intents, turn.example.tags)[0]["slots"]
        if len(slots) == 1 and slots[0]["name"] in ("date", "group", "minutes"):
            s = slots[0]
            prev = getattr(old, s["name"])
            if prev:
                value = turn.example.text[s["start"] : s["end"]]
                fact = ("same_" if normalized(value) == normalized(prev) else "other_") + s["name"]
                turn = replace(turn, history=replace(h, evidence=fact))
        rows.append(Sample(tuple(frames), turn, label))
    raise ValueError("insufficient unique held-out examples")


def build(seed, size, holdout):
    reserved = held_out()
    groups = {}
    for offset, split in enumerate(("dev", "calibration", "train")):
        rows = generate(seed + offset, size if split == "train" else holdout, split, reserved)
        groups[split] = rows
        reserved.update(normalized(s.turn.example.text) for s in rows)
    return groups
