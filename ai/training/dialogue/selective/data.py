import random
from collections import Counter
from dataclasses import replace

from ai.dialogue import LIMIT
from ai.dialogue.tracking import FIELDS
from ai.training.corpus import DIALOGUE_DATA, annotate, augment, lines, normalized
from ai.training.dialogue.history.rollout import held_out
from ai.training.dialogue.ranking.data import Frame, context
from ai.training.dialogue.tracking.data import Sample, values

KEYS = (*FIELDS, "topic")
FOLDER_NAME = DIALOGUE_DATA / "selective"


def templates(dev, name, columns):
    bank = {}
    for line in lines(FOLDER_NAME / (("dev_" if dev else "") + name + ".txt")):
        *keys, items = line.split(" ", columns)
        bank[tuple(keys)] = items.split("|")
    return bank


def change(frames, field, source):
    def get(f):
        return f.topic if field == "topic" else f.state[FIELDS.index(field)]

    if source == "keep":
        return get(frames[0])
    if source == "initial":
        return next((get(f) for f in reversed(frames) if get(f)), None)
    if source == "back":
        return next((get(f) for f in frames[1:] if get(f) and get(f) != get(frames[0])), None)
    return ""


class Dialogues:
    def __init__(self, seed, dev, excluded):
        self.rng = random.Random(seed)
        self.dev = dev
        self.excluded = excluded
        self.pool = values(not dev)
        self.bank = templates(dev, "fields", 2)
        self.phrases = {k: v for (k,), v in templates(dev, "phrases", 1).items()}
        self.topics = [k for k in self.phrases if k not in ("pass", "start", "previous")]
        self.corrections = []
        if not dev:
            for (key,), items in templates(False, "contrasts", 1).items():
                if key == "topic":
                    self.corrections.extend(items)
                elif key in FIELDS:
                    self.bank[key, "set"].extend(items)
                else:
                    self.phrases[key].extend(items)
            for line in lines(DIALOGUE_DATA / "transition" / "transition.txt"):
                op, _, _, text = line.split(" ", 3)
                if op in ("switch", "pass", "earliest", "recent"):
                    self.phrases["pass"].append(text)
                elif op == "refine":
                    self.corrections.append(text)
        self.stats = Counter()

    def frame(self):
        return Frame(self.rng.choice(self.topics[:4]), tuple(self.rng.choice(self.pool[k]) for k in FIELDS))

    def inject(self, frames, key):
        current = frames[0]
        if key == "topic":
            return replace(current, topic=self.rng.choice([q for q in self.topics[:4] if q != current.topic]))
        vals = list(current.state)
        i = FIELDS.index(key)
        vals[i] = self.rng.choice([v for v in self.pool[key] if v != vals[i]])
        return replace(current, state=tuple(vals))

    def render(self, frames, mode, ops):
        rng = self.rng
        src = dict.fromkeys(KEYS, "keep")
        src.update(ops)
        pieces = []
        topic = change(frames, "topic", src["topic"])
        if mode == "edit":
            for key, op in ops.items():
                if key == "topic" and op == "set":
                    topic = rng.choice(self.topics)
                    phrase = rng.choice(self.phrases[topic])
                    if len(ops) == 1 and not self.dev:
                        phrase = rng.choice(self.corrections).replace("@", phrase)
                else:
                    phrase = rng.choice(self.bank[key, op])
                pieces.append(phrase)
            if not topic or topic in ("gaps", "lunch") and src["subject"] not in ("keep", "reset"):
                return None
            if len(ops) == 1 and rng.random() < 0.61:
                k = rng.choice([f for f in KEYS if f not in ops])
                pieces.append(rng.choice(self.bank[k, "keep"]))
            rng.shuffle(pieces)
            text = rng.choice((" а ", " и ", ", ", " но ", " ")).join(pieces)
            if not self.dev and rng.random() < 0.53:
                text = (
                    rng.choice(
                        (
                            "ошибка ",
                            "тогда ",
                            "не так ",
                            "нет ",
                            "поправка ",
                            "сорри ",
                            "не угадал ",
                            "стоп ",
                            "не понял ",
                            "погоди ",
                            "я ошибся ",
                            "только ",
                            "поменяй только ",
                            "не то ",
                            "нет же ",
                            "исправь только ",
                            "неправильно ",
                            "нет вообще-то ",
                        )
                    )
                    + text
                )
        else:
            text = rng.choice(self.phrases[mode])
            if "@" in text:
                text = text.replace("@", rng.choice(self.phrases[rng.choice(self.topics)]))
            if mode != "pass":
                topic = frames[1 if mode == "previous" else -1].topic
        if self.dev:
            text = rng.choice(("слушай ка ", "ладно тогда ", "плиз ", "ну ка ", "эй ", "")) + text
        else:
            if rng.random() < 0.54:
                text = (
                    rng.choice(
                        (
                            "а ",
                            "давай ",
                            "ой ",
                            "теперь ",
                            "так ",
                            "ок ",
                            "смотри ",
                            "плиз ",
                            "блин ",
                            "хочу ",
                            "можно ",
                            "ещё ",
                            "слушай ",
                            "сейчас ",
                            "хмм ",
                            "ты можешь ",
                        )
                    )
                    + text
                )
            if rng.random() < 0.5:
                text += rng.choice(
                    (
                        " пожалуйста",
                        " плиз",
                        " пж",
                        " ещё раз",
                        " снова",
                        " всё же",
                        " теперь",
                        " ок",
                        " только",
                        " тогда",
                        " вообще-то",
                        " прошу",
                        " обратно",
                    )
                )
            if mode == "edit" and rng.random() < 0.27:
                text += rng.choice(
                    (
                        " остальное как есть",
                        " всё остальное сохрани",
                        " остальное верно",
                        " остальное не трогай",
                        " других изменений нет",
                        " остальное как было",
                    )
                )
        bindings = {k: rng.choice(v) for k, v in self.pool.items() if "{" + k + "}" in text}
        intent = "unknown" if mode == "pass" else "schedule." + topic
        row = annotate("free " + intent + " " + text, bindings)
        if not self.dev and rng.random() < 0.34:
            row = augment(row, rng, rng.choice((1, 3, 8, 2)))
        if normalized(row.text) in self.excluded:
            return None
        if mode == "edit":
            new = []
            for key in FIELDS:
                value = change(frames, key, src[key])
                if value is None:
                    return None
                if src[key] == "set":
                    value = next(v for k, v in bindings.items() if k.split(".")[0] == key)
                new.append(value)
            if topic in ("gaps", "lunch"):
                new[2] = ""
            following = Frame(topic, tuple(new))
        elif mode == "pass":
            following = None
        else:
            following = frames[1 if mode == "previous" else -1]
        return Sample(context(frames), mode, row, src), following

    def build(self, count):
        rng = self.rng
        rows = []
        for chain in range(count):
            frames = [self.frame() for _ in range(rng.randint(3, 7))]
            for i in range(10):
                for attempt in range(200):
                    mode = "edit"
                    state = frames
                    ops = {}
                    if i in (0, 5):
                        key = rng.choice(KEYS)
                        state = [self.inject(frames, key), *frames[: LIMIT - 1]]
                        ops[key] = rng.choice(("back", "back", "set"))
                    elif i in (1, 6):
                        ops[rng.choice(KEYS)] = "set"
                    elif i in (3, 8):
                        mode = "pass"
                    elif i == 9:
                        mode = rng.choice(("start", "previous"))
                    elif i == 4:
                        ops[rng.choice(KEYS)] = "initial"
                    elif i == 7:
                        ops[rng.choice(("subject", "group"))] = "reset"
                    else:
                        a, b = rng.sample(KEYS, 2)
                        ops[a], ops[b] = "back", rng.choice(("back", "initial", "set"))
                    result = self.render(state, mode, ops)
                    if result:
                        break
                else:
                    raise ValueError(f"unable to render {mode}, {ops}")
                sample, following = result
                rows.append(sample)
                self.stats["injected" if i in (0, 5) else "follow" if i in (1, 6) else mode] += 1
                if following:
                    frames = [following, *state[: LIMIT - 1]]
        return rows


def build(seed, chains, validation):
    excluded = held_out()
    dev = Dialogues(seed + 1, True, excluded).build(validation)
    excluded.update(normalized(r.example.text) for r in dev)
    generator = Dialogues(seed, False, excluded)
    train = generator.build(chains)
    return train, dev, generator.stats
