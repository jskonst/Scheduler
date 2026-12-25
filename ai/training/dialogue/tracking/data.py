import json
import random
from collections import defaultdict
from dataclasses import dataclass

from ai.dialogue import LIVE, History
from ai.dialogue.tracking import FIELDS
from ai.schema import QUESTIONS
from ai.training.corpus import DATA, DIALOGUE_DATA, Example, annotate, augment, lines, normalized
from ai.training.dialogue.history.rollout import held_out

FORMS = {
    "dat": "математике физике информатике химии вышке алгебре английскому программированию биологии "
    "истории геометрии экономике статистике сопромату теормеху матану философии БЖД механике",
    "acc": "математику физику информатику химию вышку алгебру английский программирование биологию "
    "историю геометрию экономику статистику сопромат теормех матан философию БЖД механику",
}
MULTI = {
    "dat": [
        "высшей математике",
        "истории России",
        "базам данных",
        "английскому языку",
        "иностранному языку",
        "теории вероятностей",
        "начертательной геометрии",
        "анализу данных",
    ],
    "acc": [
        "высшую математику",
        "историю России",
        "базы данных",
        "английский язык",
        "иностранный язык",
        "теорию вероятностей",
        "начертательную геометрию",
        "анализ данных",
    ],
}


@dataclass(frozen=True)
class Sample:
    history: History
    mode: str
    example: Example
    sources: dict

    @property
    def tokens(self):
        return self.example.tokens


def patterns(training):
    groups = defaultdict(list)
    data = lines(DIALOGUE_DATA / "tracking" / ("tracking.txt" if training else "tracking_dev.txt"))
    if training:
        data.extend(lines(DIALOGUE_DATA / "tracking" / "tracking_extra.txt"))
        for line in lines(DIALOGUE_DATA / "tracking" / "trajectory.txt"):
            relation, topic, text = line.split(" ", 2)
            if "{minutes}" in text:
                continue
            if relation == "follow":
                data.append(f"{topic} {'krr' if topic in LIVE else 'kkr'} {text}")
            elif relation == "pass":
                data.append("pass rrr " + text)
    for line in data:
        topic, spec, text = line.split(" ", 2)
        if topic not in (*QUESTIONS, "pass", "carry") or len(spec) != 3 or set(spec) - set("krb"):
            raise ValueError(line)
        if topic == "pass":
            bucket = "pass"
        elif "b" in spec:
            bucket = "back"
        elif "{subject" in text:
            bucket = "subject"
        elif topic == "carry":
            bucket = "carry"
        elif spec[-1] == "k":
            bucket = "pronoun"
        else:
            bucket = "general"
        groups[bucket].append((topic, spec, text))
    return groups


def values(training):
    common = json.loads((DATA / "values.json").read_text(encoding="utf-8"))
    fields = {
        "date": "завтра сегодня послезавтра пятницу четверг среду субботу понедельник вторник воскресенье".split(),
        "group": [v for v in common["group"] if " " not in v]
        + [f"{i}/{j}" for i in range(1, 7) for j in (389, 571, 654, 734)],
        "subject": common["subject"],
        "subject.gen": common["subject.gen"],
    }
    for form in FORMS:
        fields["subject." + form] = FORMS[form].split() + MULTI[form]
    if training:
        for line in lines(DIALOGUE_DATA / "tracking" / "courses.txt"):
            noun, *adjectives = line.split()
            stem = noun[:-1] if noun.endswith(("а", "я")) else noun
            for adj in adjectives:
                root = adj[:-2]
                fields["subject"].append(adj + " " + noun)
                if noun.endswith("ь"):
                    for form in ("subject.gen", "subject.dat"):
                        fields[form].append(root + "ой " + noun[:-1] + "и")
                    fields["subject.acc"].append(root + "ую " + noun)
                    continue
                if stem == noun:
                    suffix = "е" if root.endswith(("ш", "щ", "ж", "ч")) else "о"
                    fields["subject.gen"].append(root + suffix + "го " + noun + "а")
                    fields["subject.dat"].append(root + suffix + "му " + noun + "у")
                    fields["subject.acc"].append(adj + " " + noun)
                    continue
                indirect = root + ("ей" if root.endswith(("ш", "щ", "ж", "ч")) else "ой")
                gen = stem + ("и" if noun.endswith("я") or stem[-1] in "гкхшщжч" else "ы")
                fields["subject.gen"].append(indirect + " " + gen)
                fields["subject.dat"].append(indirect + " " + stem + ("и" if noun.endswith("ия") else "е"))
                fields["subject.acc"].append(root + "ую " + stem + ("ю" if noun.endswith("я") else "у"))
    if not training:
        fields.update(
            group=["АФ-83", "2/831", "4/735", "КП-49"],
            subject=["криминология", "финансовый учёт", "прикладная механика", "риторика"],
        )
        fields["subject.gen"] = ["риторики", "финансового учёта", "криминологии"]
        fields["subject.dat"] = ["риторике", "финансовому учёту", "криминологии"]
        fields["subject.acc"] = ["риторику", "финансовый учёт", "криминологию"]
    return fields


def generate(seed, count, training, excluded):
    rng = random.Random(seed)
    bank, pool = patterns(training), values(training)
    rows = []
    for i in range(count):
        h = History()
        state = dict.fromkeys(FIELDS, "")
        prior = dict.fromkeys(FIELDS, "")
        for _ in range(8 + i % 8):
            for attempt in range(200):
                buckets = ["subject"] * 4 + ["general"] * 3 + ["pass"]
                if h.last:
                    buckets += ["carry"] * 3 + ["back"] * 2
                    if h.subject_active:
                        buckets += ["pronoun"] * 4
                bucket = rng.choice(buckets)
                topic, spec, text = rng.choice(bank[bucket])
                if topic == "carry" and not h.last:
                    continue
                if any(c == "b" and not prior[k] for k, c in zip(FIELDS, spec)):
                    continue
                if (
                    bucket == "carry"
                    and not h.subject_active
                    and any(
                        term in text for term in ("предмет", "дисциплин", "по ней", "по нему", "она ", " её ")
                    )
                ):
                    continue
                bindings = {k: rng.choice(v) for k, v in pool.items()}
                if training and rng.random() < 0.47:
                    text = (
                        rng.choice(
                            (
                                "ещё ",
                                "ок ",
                                "а ",
                                "ну ",
                                "скажи ",
                                "теперь ",
                                "так ",
                                "тогда ",
                                "блин ",
                                "кстати ",
                                "слушай ",
                                "и ",
                                "лучше ",
                                "давай ",
                            )
                        )
                        + text
                    )
                if training and rng.random() < 0.39:
                    text += rng.choice(
                        (
                            " плиз",
                            " пж",
                            " тогда",
                            " ещё",
                            " тоже",
                            " по расписанию",
                            " вообще",
                            " пожалуйста",
                        )
                    )
                mode = topic if topic in ("carry", "pass") else "request"
                q = h.last if mode == "carry" else topic
                intent = "unknown" if mode == "pass" else ("next_lesson." if q in LIVE else "schedule.") + q
                row = annotate("free " + intent + " " + text, bindings)
                if training:
                    row = augment(row, rng, rng.choice((0, 0, 1, 3, 8, 0)))
                if normalized(row.text) not in excluded:
                    break
            else:
                raise ValueError("insufficient disjoint dialogue examples")
            sources = {}
            for name, op in zip(FIELDS, spec, strict=True):
                value = next(
                    (v for k, v in bindings.items() if k.split(".")[0] == name and "{" + k + "}" in text), ""
                )
                source = "set" if value else dict(k="keep", r="reset", b="back")[op]
                if not h.last and source == "keep":
                    source = "reset"
                sources[name] = source
                if mode != "pass":
                    new = dict(set=value, keep=state[name], reset="", back=prior[name])[source]
                    if state[name] and state[name] != new:
                        prior[name] = state[name]
                    state[name] = new
            rows.append(Sample(h, mode, row, sources))
            if mode != "pass":
                h = History(
                    last=q,
                    previous=h.last,
                    topics=(q, *h.topics[:14]),
                    selected=q in ("first", "last", *LIVE),
                    group_active=bool(state["group"]),
                    subject_active=bool(state["subject"]),
                    other_day=state["date"] not in ("", "сегодня"),
                )
    return rows


def build(seed, chains, validation):
    excluded = held_out()
    dev = generate(seed + 1, validation, False, excluded)
    excluded.update(normalized(r.example.text) for r in dev)
    return generate(seed, chains, True, excluded), dev
