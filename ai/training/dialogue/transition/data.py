import random
from collections import defaultdict
from dataclasses import replace

from ai.dialogue import LIVE
from ai.dialogue.tracking import FIELDS
from ai.dialogue.transition import locate
from ai.schema import QUESTIONS
from ai.training.corpus import DIALOGUE_DATA, annotate, augment, lines, normalized
from ai.training.dialogue.history.rollout import held_out
from ai.training.dialogue.ranking.data import Frame, RankedSample, context, contrast, generate, templates
from ai.training.dialogue.tracking.data import values


def variations(seed, count, training, excluded):
    rng = random.Random(seed)
    bank = defaultdict(list)
    for line in lines(
        DIALOGUE_DATA / "transition" / ("transition.txt" if training else "transition_dev.txt")
    ):
        op, topic, spec, text = line.split(" ", 3)
        bank[op].append((topic, spec, text))
    aliases = templates(training)[1]
    if training:
        for line in lines(DIALOGUE_DATA / "transition" / "transition_topics.txt"):
            topic, forms = line.split(" ", 1)
            aliases[topic].extend(forms.split("|"))
    pool = values(training)
    topics = [q for q in QUESTIONS if q not in LIVE]
    weights = dict(
        start=2,
        previous=1,
        recent=4,
        earliest=4,
        back=6,
        switch=5,
        request=4,
        repair=6,
        refine=4,
        carry=2,
        **{"pass": 3},
    )
    if training:
        weights["pass"] = 6
    plan = [k for k, n in weights.items() for _ in range(n)]
    samples = []
    for i in range(count):
        op = plan[i % len(plan)]
        for attempt in range(250):
            topic, spec, text = rng.choice(bank[op])
            bindings = {k: rng.choice(v) for k, v in pool.items() if "{" + k + "}" in text}
            slots = {k.split(".")[0]: v for k, v in bindings.items()}
            if topic == "@":
                topic = rng.choice(topics)
                text = text.replace("@", rng.choice(aliases[topic]))
            frames = []
            for _ in range(rng.randint(3, 15)):
                old = rng.choice(frames) if frames else None
                state = tuple(
                    old.state[j] if old and rng.random() < 0.46 else rng.choice(pool[name])
                    for j, name in enumerate(FIELDS)
                )
                frames.append(Frame(rng.choice(topics), state))
            mode, selector = op, "current"
            if op in ("start", "previous", "earliest", "recent"):
                mode, selector = "restore", op
                if op in ("earliest", "recent"):
                    for j in rng.sample(range(len(frames)), 2):
                        frames[j] = replace(frames[j], topic=topic)
            elif op == "back":
                mode, selector = "carry", "back"
            elif op == "repair":
                wrong = list(frames[0].state)
                for field, value in slots.items():
                    j = FIELDS.index(field)
                    wrong[j] = rng.choice(pool[field])
                    if wrong[j] == value:
                        wrong[j] = frames[-1].state[j]
                frames[0] = Frame(rng.choice(["count", "first", "day", "last"]), tuple(wrong))
                if any(wrong[FIELDS.index(k)] == v for k, v in slots.items()):
                    continue
            elif op == "refine":
                frames[0] = replace(frames[0], topic=rng.choice([q for q in topics if q != topic]))
            if op != "back" and rng.random() < 0.4:
                group, date, subject = frames[0].state
                frames[0] = Frame(frames[0].topic, (group, date, "" if "subject" not in slots else subject))
            h = context(frames)
            if op == "back" and spec[-1] == "b" and h.last in ("gaps", "lunch"):
                continue
            index = locate(h, FIELDS[spec.index("b")] if selector == "back" else selector, topic)
            if index is None:
                continue
            if mode == "restore":
                topic = h.topics[index]
            elif topic == "*":
                topic = h.last
            if training and rng.random() < 0.5:
                text = (
                    rng.choice(
                        (
                            "ой ",
                            "тогда ",
                            "да ",
                            "слушай ",
                            "давай ",
                            "стоп ",
                            "ок ",
                            "ладно ",
                            "постой ",
                            "а ",
                            "погоди ",
                            "ещё ",
                            "так ",
                            "смотри ",
                            "сейчас ",
                            "блин ",
                        )
                    )
                    + text
                )
            if training and rng.random() < 0.43:
                text += rng.choice(
                    (" пожалуйста", " плиз", " пж", " ещё раз", " сейчас", " тогда", " всё же", " теперь")
                )
            row = annotate(
                "free " + ("unknown" if op == "pass" else "schedule." + topic) + " " + text, bindings
            )
            if training:
                row = augment(row, rng, rng.choice((0, 0, 0, 3, 8, 1)))
            if normalized(row.text) not in excluded:
                break
        else:
            raise ValueError(f"exhausted {op} patterns")
        sources = {
            f: "set" if f in slots else dict(k="keep", b="back", r="reset")[c]
            for f, c in zip(FIELDS, spec, strict=True)
        }
        samples.append(RankedSample(h, mode, row, sources, index, selector))
    return samples


def ordinal_sets(seed, count, excluded):
    rng = random.Random(seed)
    pool = values(True)

    def phrases(name):
        return {
            key: items.split("|")
            for key, items in (s.split(" ", 1) for s in lines(DIALOGUE_DATA / "transition" / name))
        }

    queries, names = phrases("ordinal.txt"), phrases("ordinal_names.txt")
    patterns = [s.split("|") for s in lines(DIALOGUE_DATA / "transition" / "ordinal_pairs.txt")]
    topics = tuple(queries)
    rows = []
    for i in range(count):
        topic = topics[i % len(topics)]
        others = [q for q in topics if q != topic]
        history = [rng.choice(others) for _ in range(rng.randint(5, 15))]
        for j in rng.sample(range(1, len(history) - 1), 2):
            history[j] = topic
        h = context([Frame(q, tuple(rng.choice(pool[f]) for f in FIELDS)) for q in history])
        for attempt in range(250):
            query = rng.choice(queries[topic])
            first, last, switch = (s.replace("@", query) for s in rng.choice(patterns))
            if rng.random() < 0.45:
                verb = rng.choice(("покажи", "напомни", "верни", "повтори", "а где", "хочу", "найди в чате"))
                noun = rng.choice(names[topic])
                early, late = rng.choice(
                    (
                        ("первый", "последний"),
                        ("самый ранний", "самый свежий"),
                        ("изначальный", "недавний"),
                        ("первоначальный", "прошлый"),
                    )
                )
                first, last = (f"{verb} {adjective} {noun}" for adjective in (early, late))
            bindings = {f: rng.choice(pool[f]) for f in ("group", "date")}
            if bindings["date"] not in ("сегодня", "завтра", "послезавтра"):
                switch = switch.replace("{date}", "на {date}")
            group = []
            for selector, text in zip(("earliest", "recent", "current"), (first, last, switch), strict=True):
                fresh = selector == "current"
                row = annotate("free schedule." + topic + " " + text, bindings if fresh else {})
                row = augment(row, rng, rng.choice((0, 0, 0, 3, 8, 1)))
                if normalized(row.text) in excluded:
                    break
                sources = (
                    dict(group="set", date="set", subject="reset") if fresh else dict.fromkeys(FIELDS, "keep")
                )
                group.append(
                    RankedSample(
                        h,
                        "switch" if fresh else "restore",
                        row,
                        sources,
                        locate(h, selector, topic),
                        selector,
                    )
                )
            if len(group) == 3:
                rows.extend(group)
                break
        else:
            raise ValueError(f"exhausted ordinal expressions for {topic}")
    return rows


def build(seed, chains, extra, validation, distinctions=0):
    excluded = held_out()
    legacy = generate(2021, 240, False, excluded)
    excluded.update(normalized(r.example.text) for r in legacy)
    dev = variations(seed + 1, validation, False, excluded)
    excluded.update(normalized(r.example.text) for r in dev)
    dialogs = generate(seed, chains, True, excluded)
    current = variations(seed + 2, extra, True, excluded)
    pairs = contrast(dialogs + current, seed + 3)
    sets = ordinal_sets(seed + 4, distinctions, excluded)
    return (
        dialogs + current + pairs + sets,
        dev,
        dict(turns=len(dialogs), variations=len(current), permutations=len(pairs), distinctions=len(sets)),
    )
