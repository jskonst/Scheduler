import random
from dataclasses import dataclass

from ai.dialogue import History
from ai.training.corpus import Example, annotate, bank, normalized
from ai.training.dialogue.history.rollout import held_out
from ai.training.dialogue.tracking.data import Sample

DAYS = ("сегодня", "завтра", "среду", "четверг", "пятницу", "субботу")
SUBJECTS = (
    ("физика", "физике", "физику", "физики"),
    ("химия", "химии", "химию", "химии"),
    ("алгебра", "алгебре", "алгебру", "алгебры"),
    ("история", "истории", "историю", "истории"),
    ("информатика", "информатике", "информатику", "информатики"),
    ("программирование", "программированию", "программирование", "программирования"),
    ("теория вероятностей", "теории вероятностей", "теорию вероятностей", "теории вероятностей"),
    ("высшая математика", "высшей математике", "высшую математику", "высшей математики"),
    ("английский язык", "английскому языку", "английский язык", "английского языка"),
    ("базы данных", "базам данных", "базы данных", "баз данных"),
    (
        "начертательная геометрия",
        "начертательной геометрии",
        "начертательную геометрию",
        "начертательной геометрии",
    ),
    ("компьютерные сети", "компьютерным сетям", "компьютерные сети", "компьютерных сетей"),
    ("линейная алгебра", "линейной алгебре", "линейную алгебру", "линейной алгебры"),
    ("физра", "физре", "физру", "физры"),
    ("тервер", "терверу", "тервер", "тервера"),
    ("матан", "матану", "матан", "матана"),
    ("линал", "линалу", "линал", "линала"),
    ("операционные системы", "операционным системам", "операционные системы", "операционных систем"),
    ("сопромат", "сопромату", "сопромат", "сопромата"),
    ("прога", "проге", "прогу", "проги"),
    ("теормех", "теормеху", "теормех", "теормеха"),
    ("вышка", "вышке", "вышку", "вышки"),
    ("экономика", "экономике", "экономику", "экономики"),
    ("статистика", "статистике", "статистику", "статистики"),
    ("бухгалтерский учёт", "бухгалтерскому учёту", "бухгалтерский учёт", "бухгалтерского учёта"),
    ("теория автоматов", "теории автоматов", "теорию автоматов", "теории автоматов"),
    ("философия", "философии", "философию", "философии"),
    ("риторика", "риторике", "риторику", "риторики"),
)
SWITCH = ("swap", "day", "count", "first", "last")
ROUTES = (
    ("count", "swap", "same", "all", "total", "day", "ask", "count", "same_count", "all", "pass"),
    ("day", "ask", "day", "same_count", "swap", "total", "first", "last", "all", "pass"),
    ("first", "swap", "all", "count", "same", "ask", "last", "swap", "same", "total", "pass"),
    ("last", "same_count", "total", "ask", "count", "swap", "same_count", "day", "all", "pass"),
    ("count", "same_count", "day", "all", "day", "swap", "ask", "day", "total", "pass"),
)


@dataclass(frozen=True)
class State:
    group: str = ""
    date: int = 0
    subject: str = ""
    topic: str = "day"


@dataclass(frozen=True)
class Turn:
    example: Example
    mode: str
    sources: dict
    expected: State

    def sample(self, history):
        return Sample(history or History(), self.mode, self.example, self.sources)


def make_turn(rng, forms, op, start, old, dev):
    pick = rng.choice
    new = pick(SUBJECTS[-4:] if dev else SUBJECTS[:-4])
    if old.subject:
        new = pick([s for s in (SUBJECTS[-4:] if dev else SUBJECTS[:-4]) if old.subject not in s])
    pattern = pick(forms[op])
    subject = ""
    for key, value in zip(("@n", "@", "@a", "@g"), new):
        if (key == "@" and any(k in pattern for k in ("@n", "@a", "@g"))) or key not in pattern:
            continue
        subject = value
        pattern = pattern.replace(key, "{subject}")
    pattern = pattern.replace("%", old.subject or pick(SUBJECTS)[1])
    target = (
        "change"
        if op in SWITCH
        else "clear" if op in ("total", "all") else "retain" if op.startswith("same") else op
    )
    q = {"total": "count", "all": "day", "same_count": "count", "same": old.topic, "swap": old.topic}.get(
        op, op
    )
    if target == "retain":
        subject = old.subject
    group = str(rng.randint(1, 6)) + "/" + str(rng.randint(102, 988))
    if rng.random() < 0.4:
        group = pick(("КТ", "ТВ", "БИ", "МА", "СА", "ВП")) + "-" + str(rng.randint(11, 99))
    day = rng.randrange(len(DAYS))
    parts = [pattern]
    read = target not in ("pass", "ask")
    if read and (start or rng.random() < 0.45):
        parts.append(pick(("у {group}", "для {group}", "группе {group}")))
    if read and (start or op == "same" or rng.random() < 0.51):
        parts.append(pick(("на {date}", "за {date}", "в {date}") if day >= 2 else ("на {date}", "{date}")))
    rng.shuffle(parts)
    if rng.random() < 0.7:
        parts.insert(0, pick(forms["prefix"]))
    if rng.random() < 0.58:
        tail = pick(forms["tail"])
        if not (
            len(parts) > 1
            and tail
            in ("у них", "для них", "этим ребятам", "для них же", "за тот же день", "на ту же дату", "сейчас")
        ):
            parts.append(tail)
    text = " ".join(parts).replace("#", group)
    if not read:
        ex = annotate("free unknown " + text.replace("{subject}", subject))
        return Turn(ex, target, {}, old)
    vals = dict(subject=subject, group=group, date=DAYS[day])
    ex = annotate("free schedule." + q + " " + text, vals)
    sources = {
        "group": "set" if "{group}" in text else "keep",
        "date": "set" if "{date}" in text else "keep",
        "subject": {"change": "set", "clear": "reset", "retain": "keep"}[target],
    }
    return Turn(
        ex,
        target,
        sources,
        State(
            group if sources["group"] == "set" else old.group,
            day if sources["date"] == "set" else old.date,
            subject,
            q,
        ),
    )


def chains(seed, count, exclude, dev=False):
    rng = random.Random(seed)
    forms = bank("corrections/replay_dev" if dev else "corrections/replay")
    result = []
    for _ in range(count):
        chain, state = [], State()
        for op in rng.choice(ROUTES):
            for _ in range(500):
                turn = make_turn(rng, forms, op, not chain, state, dev)
                if normalized(turn.example.text) not in exclude:
                    break
            else:
                raise ValueError(op)
            chain.append(turn)
            state = turn.expected
        result.append(chain)
    return result


def build(seed, size, validation):
    excluded = held_out()
    dev = chains(seed + 1, validation, excluded, True)
    excluded.update(normalized(t.example.text) for c in dev for t in c)
    return chains(seed, size, excluded), dev
