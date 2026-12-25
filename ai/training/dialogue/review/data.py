import random
from collections import Counter

from ai.dialogue.review import KEYS
from ai.training.corpus import DIALOGUE_DATA, annotate, augment, lines, normalized
from ai.training.dialogue.history.rollout import held_out
from ai.training.dialogue.ranking.data import Frame, context
from ai.training.dialogue.tracking.data import Sample

ROOT = DIALOGUE_DATA / "review"


def samples(seed, count, excluded, dev=False):
    rng = random.Random(seed)
    bank = {}
    for line in lines(ROOT / ("dev.txt" if dev else "parts.txt")):
        name, forms = line.split(" ", 1)
        bank[name] = forms.split("|")
    negatives = lines(ROOT / "negative.txt")[int(dev)].split("|")

    def get(name):
        return rng.choice(bank[name])

    def clause(field, source):
        if rng.random() < 0.5:
            return get("verb") + " " + get(field + "." + source)
        return get(source).replace("@", get(field))

    def item():
        frames = []
        for _ in range(rng.randint(3, 15)):
            state = tuple(
                rng.choice(values)
                for values in (
                    ("1/531", "1/513", "3/415"),
                    ("сегодня", "завтра", "пятница"),
                    ("химия", "история", "английский"),
                )
            )
            frames.append(Frame(rng.choice(("day", "count", "first", "last", "span")), state))
        return context(frames)

    rows = []
    for i in range(count):
        history = item()
        for attempt in range(250):
            a, b, c = rng.sample(KEYS, 3)
            sources = dict.fromkeys(KEYS, "keep")
            category = i % 22
            mode = "edit"
            if category <= 6:
                op = rng.choice(("back", "initial", "back"))
                sources[a] = op
                text = clause(a, op)
                if category < 5:
                    pair = [text, get(b + ".keep")]
                    rng.shuffle(pair)
                    text = rng.choice((", ", " а ", " и ", ", но ", " ")).join(pair)
            elif category <= 12:
                op = "initial" if category == 12 else "back"
                sources[a] = sources[b] = op
                if category in (10, 11):
                    sources[b] = rng.choice(("initial", "back"))
                    text = clause(a, op) + " а " + clause(b, sources[b])
                else:
                    text = get("pair_initial" if op == "initial" else "pair")
                    text = text.replace("@", get(a)).replace("#", get(b))
                if rng.random() < 0.38:
                    text += ", " + get(c + ".keep")
            elif category == 13:
                mode = "ask"
                text = get("ask").replace("@", get(a)).replace("#", get(b))
            elif category < 16:
                mode = "previous" if category == 14 else "start"
                text = get(mode)
            elif category >= 20:
                sources[a] = op = "back" if category == 20 else "initial"
                pair = get(b) + " и " + get(c)
                stable = rng.choice(
                    ("оставляем оба без правок", "сохрани на месте", "не надо менять")
                    if dev
                    else ("оставь", "сохрани", "не трогай", "не меняй", "оставляем", "оставь как есть")
                )
                keep = stable + " " + pair if rng.random() < 0.5 else pair + " " + stable
                sides = [keep, clause(a, op)]
                rng.shuffle(sides)
                text = rng.choice((", а ", ", ", " но ", " а ")).join(sides)
            else:
                mode, text = "pass", rng.choice(negatives)
            if dev:
                text = rng.choice(("", "ещё разок ", "ладно давай ", "слушай тогда ", "окей ")) + text
                text += rng.choice(("", " пжл", " пожалуйста", " мне", " ещё раз", " сейчас", " можно"))
            else:
                if rng.random() < 0.7:
                    text = (
                        rng.choice(
                            (
                                "да ",
                                "всё же ",
                                "а ",
                                "тогда ",
                                "ой ",
                                "теперь ",
                                "ещё ",
                                "ок ",
                                "блин ",
                                "кстати ",
                                "только ",
                                "постой ",
                                "смотри ",
                                "ну ",
                                "сорян ",
                                "вот ",
                                "ладно ",
                                "слушай ",
                                "давай ",
                                "потом ",
                                "хочу ",
                                "можно ",
                            )
                        )
                        + text
                    )
                if rng.random() < 0.67:
                    text += rng.choice(
                        (
                            " плиз",
                            " пж",
                            " пожалуйста",
                            " опять",
                            " и всё",
                            " остальное не трогай",
                            " потом",
                            " теперь",
                            " сейчас",
                            " давай",
                            " мне",
                            " остальное правильно",
                            " ещё раз",
                            " без других изменений",
                            " ок",
                            " только это",
                            " всё остальное так",
                        )
                    )
            row = annotate("free unknown " + text)
            if not dev:
                row = augment(row, rng, rng.choice((0, 0, 0, 0, 1, 2, 8, 3)))
            if normalized(row.text) not in excluded:
                rows.append(Sample(history, mode, row, sources))
                break
        else:
            raise ValueError(f"unable to generate {mode} samples")
    return rows


def build(seed, count, calibration, validation):
    excluded = held_out()
    dev = samples(seed + 1, validation, excluded, True)
    excluded.update(normalized(r.example.text) for r in dev)
    calibration_rows = samples(seed + 2, calibration, excluded)
    excluded.update(normalized(r.example.text) for r in calibration_rows)
    train = samples(seed, count, excluded)
    return train, calibration_rows, dev, Counter(r.mode for r in train)
