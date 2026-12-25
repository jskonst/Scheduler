import argparse
import hashlib
import json
import random
from collections import Counter
from pathlib import Path

from ai.evaluation.compare import compare
from ai.evaluation.grounded_dialogues import DAY, choices, evaluate, snapshot
from ai.runtime import Model
from ai.training.corpus import (
    DIALOGUE_TESTS,
    annotate,
    dataset,
    evaluation_sets,
    family,
    lines,
    normalized,
    training_lines,
)

FORMS = {
    "Строительная механика": "строймеху",
    "Прикладная математика": "прикладной математике",
    "Правовая культура": "правовой культуре",
    "Статистика": "статистике",
    "Философия": "филосе",
    "Визуальная проектная культура": "ВПК",
    "Технологические процессы в строительстве": "техпроцессам",
    "Налоговая система": "налоговой системе",
    "Управление персоналом": "управперсу",
    "Архитектурное проектирование": "архпроекту",
    "Ландшафтное проектирование": "ландшафтному проектированию",
    "Конструирование одежды": "конструированию одежды",
    "Логистика": "логистике",
    "Антикризисное управление": "антикризиске",
    "Маркетинг": "маркетингу",
    "Девелопмент объектов недвижимости": "Д.О.Н.",
}


def scripts(a, b, x, y, d, e, off):
    yield [
        ("open", f"У {a} {d} сколько всего занятий по {x}, можешь прикинуть?", a, d, x, "count"),
        ("follow", f"Во сколько у них первая по этой дисциплине {d}?", a, d, x, "first"),
        ("switch", f"Переключись на {b}, интересуют занятия по {y} {e}", b, e, y, "day"),
        ("last", f"У {b} {e} какая пара по этому предмету заключительная?", b, e, y, "last"),
        ("empty", f"Тогда сколько пар по {y} {off} у {a}?", a, off, y, "count"),
        ("repair", f"Не, я про {a} {d}, сколько у них пар по {x}?", a, d, x, "count"),
        ("clear", f"Теперь покажи у {a} {d} всё расписание без фильтра по предметам", a, d, "", "day"),
        ("last", f"Какая пара идёт последней {d} у {a}?", a, d, "", "last"),
    ]
    yield [
        ("open", f"Глянь, {d} у {a} с какой пары начинается день?", a, d, "", "first"),
        ("last", f"А на какой паре {d} у {a} всё заканчивается?", a, d, "", "last"),
        ("subject", f"Выведи {d} занятия у {a} только по {x}", a, d, x, "day"),
        ("follow", f"А сколько именно по этой дисциплине у {a} в тот же день?", a, d, x, "count"),
        ("switch", f"Лучше посчитай пары по {y} {e} у {b}", b, e, y, "count"),
        ("follow", f"Там во сколько первая по нему {e} у {b}?", b, e, y, "first"),
        ("clear", f"Окей, для {b} {e} покажи день без фильтров целиком", b, e, "", "day"),
        ("empty", f"Сколько будет занятий у {a} {off}, если брать все предметы?", a, off, "", "count"),
    ]
    yield [
        ("open", f"Хочу глянуть пары на день у {a} {d} по {x}", a, d, x, "day"),
        ("follow", f"А сколько лекций по этому предмету {d} у {a} выходит?", a, d, x, "count"),
        ("switch", f"Можно для {b} {e} первую по {y}?", b, e, y, "first"),
        ("last", f"А последняя по {y} во сколько {e} у {b}?", b, e, y, "last"),
        ("repair", f"Возвращаюсь к {a}, выведи {d} пары по {x}", a, d, x, "day"),
        ("empty", f"И для {a} на всякий случай проверь {off} сколько занятий по {x}", a, off, x, "count"),
        ("clear", f"Покажи все пары у {b} {e}, фильтр по предмету убери", b, e, "", "day"),
        ("follow", f"Сколько всего пар за день {e} у {b} получается?", b, e, "", "count"),
    ]


def cases(calendar, seed=3497, scenarios=scripts, *, unique_scripts=False):
    rng = random.Random(seed)
    found = set()
    for monday, table in sorted(calendar.items()):
        pool = list(choices(table, FORMS))
        rng.shuffle(pool)
        for a, first, title in pool:
            other = [r for r in pool if r[0] != a and r[1] != first and r[2] != title]
            empty = [i for i in range(7) if i not in table[a]]
            if not other or not empty:
                continue
            for index in range(3):
                if (title, index) in found:
                    continue
                found.add((title, index))
                b, second, alt = rng.choice(other)
                x, y = FORMS[title], FORMS[alt]
                templates = list(scenarios(a, b, x, y, DAY[first], DAY[second], DAY[rng.choice(empty)]))
                if unique_scripts:
                    if index or len(found) // 3 >= len(templates):
                        continue
                    index = len(found) // 3
                turns = []
                for category, text, group, when, subject, topic in templates[index]:
                    name = {x: title, y: alt, "": ""}[subject]
                    day = DAY.index(when)
                    count = sum(not name or r["Subject"] == name for r in table[group].get(day, []))
                    turns.append(
                        dict(
                            category=category,
                            text=text,
                            group=group,
                            day=day,
                            title=name,
                            topic=topic,
                            count=count,
                        )
                    )
                yield monday, {a: table[a], b: table[b]}, turns
    if len(found) != len(FORMS) * 3:
        raise ValueError(sorted(set(FORMS) - {t for t, _ in found}))


def stats(chains):
    values = Counter()
    for chain in chains:
        values["turns"] += len(chain)
        values["correct"] += sum(t["ok"] for t in chain)
        values["complete"] += all(t["ok"] for t in chain)
        values["chains"] += 1
        values["first"] += chain[0]["ok"]
        values["consecutive"] += sum(not t["ok"] and not u["ok"] for t, u in zip(chain, chain[1:]))
    return dict(values)


def probe(models, seen, filename="core_probe.txt"):
    rows = lines(DIALOGUE_TESTS / filename)
    patterns = {family(x) for x in training_lines() + lines("dev.txt")}
    patterns.update(family(line) for caseset in evaluation_sets().values() for _, line in caseset)
    if any(family(r) in patterns for r in rows):
        raise ValueError("overlapping probe template")
    examples = []
    for line in rows:
        item = annotate(line)
        if normalized(item.text) in seen:
            raise ValueError("overlapping probe text")
        examples.append(("+".join(dict.fromkeys(item.intents)), item))
    return compare(dict(zip(("baseline", "candidate"), models, strict=True)), examples, 0.7)


def main():
    parser = argparse.ArgumentParser()
    for name in ("snapshot", "bridge", "baseline", "candidate", "out"):
        parser.add_argument("--" + name, required=True, type=Path)
    parser.add_argument("--baseline-bridge", type=Path)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--transfer", action="store_true")
    group.add_argument("--verification", action="store_true")
    group.add_argument("--retention", action="store_true")
    group.add_argument("--confirmation", action="store_true")
    group.add_argument("--conversations", action="store_true")
    group.add_argument("--implicit", action="store_true")
    group.add_argument("--indirect", action="store_true")
    group.add_argument("--contrast", action="store_true")
    args = parser.parse_args()
    names, calendar = snapshot(args.snapshot)
    if args.indirect:
        from ai.evaluation.implicit_dialogues import indirect

        inputs = list(cases(calendar, 3793, indirect, unique_scripts=True))
    elif args.contrast:
        from ai.evaluation.implicit_dialogues import contrast

        inputs = list(cases(calendar, 3761, contrast))
    elif args.implicit:
        from ai.evaluation.implicit_dialogues import varied

        inputs = list(cases(calendar, 3711, varied, unique_scripts=True))
    elif args.conversations:
        from ai.evaluation.conversational_dialogues import conversations

        inputs = list(cases(calendar, 3697, conversations, unique_scripts=True))
    elif args.confirmation:
        from ai.evaluation.retention_dialogues import confirmation

        inputs = list(cases(calendar, 3673, confirmation))
    elif args.retention:
        from ai.evaluation.retention_dialogues import scripts as retention_scripts

        inputs = list(cases(calendar, 3617, retention_scripts))
    elif args.verification:
        from ai.evaluation.transfer_dialogues import verification

        inputs = list(cases(calendar, 3571, verification))
    elif args.transfer:
        from ai.evaluation.transfer_dialogues import scripts as transfer_scripts

        inputs = list(cases(calendar, 3519, transfer_scripts))
    else:
        inputs = list(cases(calendar))
    texts = {normalized(t["text"]) for _, _, turns in inputs for t in turns}
    train, dev = dataset()
    seen = {normalized(e.text) for examples in (train, dev) for e in examples}
    check_links = args.implicit or args.contrast or args.indirect
    if args.retention or args.confirmation or args.conversations or check_links:
        from ai.training.calibration import retention_samples
        from ai.training.dialogue.resume import data as resume_data

        for items in (*resume_data.build(3613), retention_samples(3613)):
            seen.update(normalized(e.text) for e in items)
    if check_links:
        from ai.training.calibration import implicit_samples
        from ai.training.dialogue.implicit.data import build

        train_links, dev_links = build(3701)
        seen.update(normalized(t.example.text) for t in train_links + dev_links)
        seen.update(normalized(row.text) for row in implicit_samples(3701))
    if not texts.isdisjoint(seen):
        raise ValueError("dialogue overlap with training or development")
    models = [Model.load(path) for path in (args.baseline, args.candidate)]
    old = list(evaluate(models[0], names, args.baseline_bridge or args.bridge, inputs))
    new = list(evaluate(models[1], names, args.bridge, inputs))
    pairs = [(x["ok"], y["ok"]) for c, d in zip(old, new, strict=True) for x, y in zip(c, d, strict=True)]
    metrics = dict(
        baseline=stats(old),
        candidate=stats(new),
        lost=sum(x and not y for x, y in pairs),
        fixed=sum(not x and y for x, y in pairs),
    )
    report = dict(
        versions=[m.version for m in models],
        unique=len(texts),
        metrics=metrics,
        corpus=hashlib.sha256(json.dumps([names, inputs], sort_keys=True).encode()).hexdigest(),
        baseline=old,
        candidate=new,
    )
    if args.implicit:
        report["probe"] = probe(models, seen | texts, "implicit_probe.txt")
    elif not (args.verification or args.confirmation or args.conversations or args.contrast or args.indirect):
        filename = "transfer_probe.txt" if args.transfer else "core_probe.txt"
        report["probe"] = probe(models, seen, "retention_probe.txt" if args.retention else filename)
    with args.out.open("x", encoding="utf-8") as file:
        json.dump(report, file, ensure_ascii=False)
    print(metrics, report.get("probe", {}).get("summary"))


if __name__ == "__main__":
    main()
