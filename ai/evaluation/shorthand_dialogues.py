import argparse
import hashlib
import json
import random
from collections import defaultdict
from pathlib import Path

from ai.evaluation.grounded_dialogues import DAY, evaluate, metrics, snapshot
from ai.runtime import Model
from ai.training.corpus import normalized

POLYTECH = {
    "Инженерная графика": ("инжухе", "local"),
    "Конструирование одежды": ("конструшке", "local"),
    "Строительные материалы": ("стройматам", "local"),
    "Бухгалтерский учет и аудит": ("бухучётке", "local"),
    "Архитектурное проектирование": ("архпроектке", "local"),
    "Технологические процессы в строительстве": ("техпроцессам", "local"),
    "Физическая культура": ("физухе", "casual"),
    "Математика": ("матёше", "casual"),
    "Химия": ("химозе", "casual"),
    "Электротехника": ("электротеху", "casual"),
    "Безопасность жизнедеятельности": ("Б.Ж.Д.", "initials"),
    "Визуальная проектная культура": ("ВПК", "initials"),
    "Девелопмент объектов недвижимости": ("Д.О.Н.", "initials"),
    "Налоговая система": ("налсист", "novel"),
    "Прикладная математика": ("приклмату", "novel"),
    "Финансовый менеджмент": ("финменедж", "novel"),
    "Психология общения": ("психобщ", "novel"),
    "Строительная механика": ("стромйеху", "typo"),
    "Иностранный язык": ("инязкиу", "typo"),
    "Материаловедение": ("матвдеу", "typo"),
}
FIXTURES = {
    "ispu": {
        "Релейная защита и автоматика": ("релейке", "local"),
        "Тепловые электрические станции": ("тэске", "local"),
        "Электрические системы и сети": ("элсетям", "local"),
        "Теоретические основы электротехники": ("тоешке", "local"),
        "Электрические машины": ("элмаашам", "typo"),
        "Высоковольтная техника": ("высоктех", "novel"),
        "Системы автоматического регулирования": ("С.А.Р.", "initials"),
    },
    "isuct": {
        "Коллоидная химия": ("коллоидке", "local"),
        "Органическая химия": ("орге", "local"),
        "Неорганическая химия": ("неорге", "local"),
        "Процессы и аппараты химической технологии": ("ПиАХТ", "local"),
        "Общая химическая технология": ("охтшек", "typo"),
        "Промышленная экология": ("промэкол", "novel"),
        "Основы химического анализа": ("О.Х.А.", "initials"),
    },
}


BLIND = {
    "ivgpu": {
        "Инженерная геология": ("инжгео", "local"),
        "Антикризисное управление": ("антикризиске", "local"),
        "Управление персоналом": ("управперсу", "local"),
        "Теплоснабжение": ("теплоснабу", "local"),
        "Информатика": ("информашке", "casual"),
        "Статистика": ("стате", "casual"),
        "Физика": ("физону", "casual"),
        "Философия": ("филосе", "casual"),
        "Техническая механика": ("техмеху", "casual"),
        "Информационные технологии в профессиональной деятельности": ("ИТвПД", "initials"),
        "Бухгалтерский и управленческий учет": ("Б.и.У.У.", "initials"),
        "Контроль качества сварных соединений": ("К. К. С. С.", "initials"),
        "История русской архитектуры": ("ИРА", "initials"),
        "Архитектурное законодательство и нормирование": ("АЗиН", "initials"),
        "Ландшафтное проектирование": ("ландпроект", "novel"),
        "Устройство автомобилей": ("устравто", "novel"),
        "Управление торговлей": ("упрторг", "novel"),
        "Транспортные сооружения": ("трансоор", "novel"),
        "Охрана труда": ("охртруд", "novel"),
        "Бизнес-планирование": ("бизнеслапну", "typo"),
        "Строительные материалы": ("строймтаам", "typo"),
        "Конструирование одежды": ("констуршке", "typo"),
    },
    "ispu": {
        "Электроснабжение": ("элснабу", "local"),
        "Теплотехника": ("теплотеху", "local"),
        "Релейная защита и автоматика": ("релейку", "local"),
        "Теория автоматического управления": ("Т.А.У.", "initials"),
        "Математическое моделирование": ("матмод", "novel"),
        "Электрические системы и сети": ("элстям", "typo"),
    },
    "isuct": {
        "Органическая химия": ("органичке", "local"),
        "Неорганическая химия": ("неорганичке", "local"),
        "Электрохимия": ("элхиму", "local"),
        "Технология электрохимических производств": ("Т.Э.П.", "initials"),
        "Физические методы исследования": ("ФМИ", "initials"),
        "Химическая кинетика": ("химкин", "novel"),
    },
}


def synthetic(vocabulary):
    subjects = list(vocabulary)
    table = {}
    for i, subject in enumerate(subjects):
        group = f"ПР-{i+11}"
        table[group] = {
            i
            % 6: [
                dict(Subject=subject, Start="08:00", End="09:30"),
                dict(Subject="Физика", Start="09:50", End="11:20"),
            ]
        }
    return sorted(subjects + ["Физика"]), {"2026-10-12": table}


def scenarios(calendar, vocabulary, seed=3319, blind=False):
    rng = random.Random(seed)
    buckets = defaultdict(list)
    for monday, table in sorted(calendar.items()):
        pool = [
            (group, day, title)
            for group, days in table.items()
            for day, lessons in days.items()
            for title in sorted({item["Subject"] for item in lessons} & vocabulary.keys())
        ]
        for a, first, title in pool:
            other = [row for row in pool if row[0] != a and row[1] != first and row[2] != title]
            if not other:
                continue
            b, second, next_title = rng.choice(other)
            x, category = vocabulary[title]
            y, label = vocabulary[next_title]
            when, then = DAY[first], DAY[second]
            turns = []

            def add(kind, text, group, day, name, topic):
                count = sum(not name or r["Subject"] == name for r in table[group].get(day, []))
                turns.append(
                    dict(category=kind, text=text, group=group, day=day, title=name, topic=topic, count=count)
                )

            add(
                category,
                rng.choice(
                    (
                        f"Подскажи, у {a} {when} сколько пар по {x}?",
                        f"У {a} сколько пар по {x} {when}, подскажешь?",
                        f"{when.capitalize()} сколько занятий у {a} по {x}?",
                    )
                ),
                a,
                first,
                title,
                "count",
            )
            add("carry", f"А первая по ней у {a} {when} во сколько?", a, first, title, "first")
            add("switch_" + label, f"Теперь покажи у {b} {then} пары по {y}", b, second, next_title, "day")
            add("follow", f"Сколько пар по этому предмету у {b} {then}?", b, second, next_title, "count")
            add("absent", f"А у {a} {then} сколько пар по {y}?", a, second, next_title, "count")
            add("clear", f"Без фильтра, скинь все пары у {a} {when}", a, first, "", "day")
            if blind:
                turns = []
                request = rng.choice(
                    (
                        f"Чё у {a} по {x} {when}, какие пары?",
                        f"Скинь на {when} пары по {x} у {a}",
                        f"У {a} {when} по {x} покажи расписание",
                    )
                )
                add(category, request.replace("на в ", "в "), a, first, title, "day")
                add("carry", f"Сколько занятий по нему же {when} у {a}?", a, first, title, "count")
                add(
                    "switch_" + label,
                    f"Давай у {b} {then} сколько занятий по {y}?",
                    b,
                    second,
                    next_title,
                    "count",
                )
                add(
                    "follow",
                    f"А во сколько начинается первая по этому предмету {then} у {b}?",
                    b,
                    second,
                    next_title,
                    "first",
                )
                add("absent", f"Проверь, сколько пар по {x} {then} у {b}?", b, second, title, "count")
                add("clear", f"Теперь целиком расписание без фильтра у {a} {when}", a, first, "", "day")
            buckets[title].append((monday, {a: table[a], b: table[b]}, turns))
    if buckets.keys() != vocabulary.keys():
        raise ValueError(sorted(vocabulary.keys() - buckets.keys()))
    for cases in buckets.values():
        rng.shuffle(cases)
        yield from cases[:3]


def main():
    parser = argparse.ArgumentParser()
    for arg in ("snapshot", "bridge", "baseline", "candidate", "out"):
        parser.add_argument("--" + arg, required=True, type=Path)
    parser.add_argument("--blind", action="store_true")
    args = parser.parse_args()
    models = [Model.load(path) for path in (args.baseline, args.candidate)]
    inputs = []
    sources = BLIND if args.blind else {"ivgpu": POLYTECH, **FIXTURES}
    for school, vocab in sources.items():
        names, cal = snapshot(args.snapshot) if school == "ivgpu" else synthetic(vocab)
        inputs.append((school, names, list(scenarios(cal, vocab, 3331 if args.blind else 3319, args.blind))))
    outputs = []
    for model in models:
        chains = []
        for school, names, cases in inputs:
            for chain in evaluate(model, names, args.bridge, cases, university=school):
                chains.append([dict(turn, school=school) for turn in chain])
        outputs.append(chains)
    old, new = outputs
    pairs = [(u, v) for c, d in zip(old, new, strict=True) for u, v in zip(c, d, strict=True)]
    report = dict(
        versions=[m.version for m in models],
        baseline=old,
        candidate=new,
        corpus=hashlib.sha256(json.dumps(inputs, sort_keys=True).encode()).hexdigest(),
        unique=len({normalized(v["text"]) for u, v in pairs}),
        metrics=dict(
            baseline=metrics(old),
            candidate=metrics(new),
            fixed=sum(not u["ok"] and v["ok"] for u, v in pairs),
            lost=sum(u["ok"] and not v["ok"] for u, v in pairs),
        ),
    )
    with args.out.open("x", encoding="utf-8") as file:
        json.dump(report, file, ensure_ascii=False)
    print(report["unique"], report["metrics"])


if __name__ == "__main__":
    main()
