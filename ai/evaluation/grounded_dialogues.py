import argparse
import hashlib
import json
import random
import re
import subprocess
from collections import Counter, defaultdict
from datetime import date, timedelta
from pathlib import Path

from ai.model.catalog import WIDTH
from ai.runtime import Model
from ai.server import parse_request
from ai.training.corpus import normalized

DEVELOPMENT = {
    "Технологические процессы в строительстве": "технологическим процессам",
    "Философские проблемы науки и техники": "философским проблемам",
    "Управление затратами и ценовая политика": "управлению затратами",
    "Расчет параметров технологических машин": "расчёту параметров",
    "Основы научных исследований": "основам научных",
    "Управление качеством и бережливые технологии": "управлению качеством",
}
UNSEEN = {
    "Информационные технологии в профессиональной деятельности": "информационным технологиям",
    "Бухгалтерский учет и аудит": "бухгалтерскому учёту",
    "Художественное проектирование промышленных коллекций одежды": "художественному проектированию",
    "Искусственный интеллект в индустрии моды": "искусственному интеллекту",
    "Управление разработкой программных средств и проектов": "управлению разработкой",
    "Современная архитектура и дизайн": "современной архитектуре",
    "Ландшафтная архитектура и проектирование": "ландшафтной архитектуре",
    "Основы проектирования конструкций": "основам проектирования",
    "Архитектурное законодательство и нормирование": "архитектурному законодательству",
    "Методика преподавания профессиональных дисциплин": "методике преподавания",
    "Визуальная проектная культура": "визуальной проектной",
    "Девелопмент объектов недвижимости": "девелопменту объектов",
}
FORMS = {
    "Социология": "социологии",
    "Математика": "математике",
    "Физика": "физике",
    "Прикладная математика": "прикладной математике",
    "Химия": "химии",
    "Философия": "философии",
    "Налоговая система": "налоговой системе",
    "Статистика": "статистике",
    "Макроэкономика": "макроэкономике",
    "Строительная механика": "строительной механике",
    "Антикризисное управление": "антикризисному управлению",
    "Логистика": "логистике",
    "Управление персоналом": "управлению персоналом",
    "Маркетинг": "маркетингу",
    "Ландшафтное проектирование": "ландшафтному проектированию",
    "Правовая культура": "правовой культуре",
}
DAY = ("сегодня", "завтра", "в среду", "в четверг", "в пятницу", "в субботу", "в воскресенье")


def snapshot(path):
    with path.open(encoding="utf-8-sig") as src:
        records = [row for line in src if (row := json.loads(line))["status"] == "published"]
    payload = max(records, key=lambda row: row["created_at"])["payload"]
    calendar = defaultdict(lambda: defaultdict(lambda: defaultdict(list)))
    names = set()
    for group in payload["groups"]:
        for lesson in group["lessons"]:
            if lesson["WeekType"] != "date":
                raise ValueError("the fixture must contain concrete dates")
            day = date.fromisoformat(lesson["SpecialDate"][:10])
            name = lesson["Subject"]
            names.add(name)
            monday = str(day - timedelta(days=day.weekday()))
            calendar[monday][group["name"]][day.weekday()].append(
                dict(Subject=name, Start=lesson["TimeStart"], End=lesson["TimeEnd"])
            )
    return sorted(names), calendar


def choices(table, subjects):
    for group, days in table.items():
        if not re.fullmatch("[а-яА-Я]{1,6}-[0-9]{2}[а-яА-Я]?", group):
            continue
        for day, lessons in days.items():
            for title in sorted({item["Subject"] for item in lessons} & subjects.keys()):
                yield group, day, title


def scenarios(calendar, dev=False):
    rng = random.Random(320 if dev else 321)
    titles = DEVELOPMENT if dev else UNSEEN
    cases = defaultdict(list)
    for monday, table in sorted(calendar.items()):
        other = list(choices(table, FORMS))
        for a, first, short in choices(table, titles):
            options = [item for item in other if item[0] != a and item[1] != first]
            if not options:
                continue
            b, second, exact = rng.choice(options)
            empty = next((i for i in range(6, -1, -1) if i not in table[a] and i != first), None)
            if empty is None:
                continue
            x, y = titles[short], FORMS[exact]
            turns = []

            def add(category, text, group, day, name, topic):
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

            when, then, off = DAY[first], DAY[second], DAY[empty]
            if not dev:
                if rng.randrange(2):
                    add("short", f"Какие пары у {a} по {x} {when}?", a, first, short, "day")
                else:
                    add("short", f"{when.capitalize()} у {a} сколько пар по {x}?", a, first, short, "count")
                add(
                    "follow",
                    rng.choice(
                        (
                            f"Во сколько первая по этой дисциплине {when} у {a}?",
                            f"А к первой по ней у {a} {when} во сколько приходить?",
                        )
                    ),
                    a,
                    first,
                    short,
                    "first",
                )
                tail = rng.choice(("погляди расписание", "дайте все пары", "назови занятия", "распиши пары"))
                add("tail", f"У {b} {then} по {y} {tail}", b, second, exact, "day")
                add("count", f"А у {b} {then} по нему же сколько лекций?", b, second, exact, "count")
                add(
                    "empty",
                    f"{off.capitalize()} по {y} сколько занятий будет у {a}?",
                    a,
                    empty,
                    exact,
                    "count",
                )
                add("missing", f"А для {a} {off} какие пары по {x}?", a, empty, short, "ask")
                add("resume", f"Давай заново, сколько лекций по {x} {when} у {a}?", a, first, short, "count")
                add("clear", f"У {b} {then} расписание целиком, сними фильтр", b, second, "", "day")
            else:
                add("short", f"Для {a} {when} покажи расписание по {x}", a, first, short, "day")
                add("follow", f"А первая по этому предмету у {a} {when} когда?", a, first, short, "first")
                suffix = rng.choice(("дай пары", "скинь расписание", "перечисли все занятия"))
                add("tail", f"У {b} {then} по {y} {suffix}", b, second, exact, "day")
                add("count", f"Сколько занятий по ней {then} у {b}?", b, second, exact, "count")
                add("empty", f"И {off} у {a} сколько пар по {y}?", a, empty, exact, "count")
                add("missing", f"Для {a} {off} покажи занятия по {x}", a, empty, short, "ask")
                add("resume", f"Уточняю, {when} у {a} сколько занятий по {x}?", a, first, short, "count")
                add("clear", f"Теперь все занятия без фильтра у {b} {then}", b, second, "", "day")
            cases[short].append((monday, {a: table[a], b: table[b]}, turns))
    if titles.keys() != cases.keys():
        raise ValueError(sorted(titles.keys() - cases.keys()))
    for examples in cases.values():
        rng.shuffle(examples)
        yield from examples[: 3 if dev else 5]


def evaluate(model, names, binary, scenarios, mask=False, university="ivgpu"):
    with subprocess.Popen(
        [str(binary), "-catalog"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, encoding="utf-8"
    ) as proc:

        def send(obj):
            proc.stdin.write(json.dumps(obj, ensure_ascii=False) + "\n")
            proc.stdin.flush()

        for monday, schedule, turns in scenarios:
            send(
                dict(
                    Messages=[x["text"] for x in turns],
                    Names=names,
                    Schedule=schedule,
                    Monday=monday,
                    University=university,
                )
            )
            chain = []
            for item in turns:
                row = json.loads(proc.stdout.readline())
                while "text" in row or "catalog" in row:
                    if mask:
                        for vector in row.get("evidence", []):
                            vector[WIDTH : WIDTH + 3] = [0] * 3
                            vector[-1] = 0
                    send(parse_request(model, row))
                    row = json.loads(proc.stdout.readline())
                q = row["Query"]
                question = q["Question"]
                resolved = row["Resolved"]
                if item["topic"] == "ask":
                    ok = not resolved and item["title"] in row.get("Options", [])
                else:
                    ok = (
                        resolved
                        and question["Subject"] == item["title"]
                        and (question["Kind"] or "day") == item["topic"]
                        and q["Group"].casefold() == item["group"].casefold()
                        and q["Offset"] == item["day"]
                        and row.get("Lessons") == item["count"]
                    )
                chain.append(dict(**item, monday=monday, actual=row, ok=ok))
            yield chain
        proc.stdin.close()
        if proc.wait():
            raise RuntimeError("replay failed")


def metrics(chains):
    stats = Counter()
    for c in chains:
        stats["complete"] += all(t["ok"] for t in c)
        stats["chains"] += 1
        stats["repeat"] += sum(not u["ok"] and not v["ok"] for u, v in zip(c, c[1:]))
        for t in c:
            stats[t["category"]] += t["ok"]
            stats["correct"] += t["ok"]
            stats["total"] += 1
    return stats


def main():
    parser = argparse.ArgumentParser()
    for key in ("snapshot", "bridge", "baseline", "candidate", "out"):
        parser.add_argument("--" + key, required=True, type=Path)
    parser.add_argument("--dev", action="store_true")
    parser.add_argument("--ablation", action="store_true")
    args = parser.parse_args()
    names, calendar = snapshot(args.snapshot)
    cases = list(scenarios(calendar, args.dev))
    models = [Model.load(path) for path in (args.baseline, args.candidate)]
    old, new = [list(evaluate(m, names, args.bridge, cases)) for m in models]
    pairs = [(u, v) for c, d in zip(old, new, strict=True) for u, v in zip(c, d, strict=True)]
    report = dict(
        versions=[m.version for m in models],
        baseline=old,
        candidate=new,
        corpus=hashlib.sha256(json.dumps([names, cases], sort_keys=True).encode()).hexdigest(),
        unique=len({normalized(v["text"]) for u, v in pairs}),
        metrics=dict(
            baseline=metrics(old),
            candidate=metrics(new),
            fixed=sum(not u["ok"] and v["ok"] for u, v in pairs),
            lost=sum(u["ok"] and not v["ok"] for u, v in pairs),
        ),
    )
    if args.ablation:
        control = list(evaluate(models[1], names, args.bridge, cases, mask=True))
        report["metrics"]["without_schedule"] = metrics(control)
    with args.out.open("x", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False)
    print(report["unique"], report["metrics"])


if __name__ == "__main__":
    main()
