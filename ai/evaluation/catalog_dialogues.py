import argparse
import hashlib
import json
import subprocess
from pathlib import Path

from ai.runtime import Model
from ai.server import parse_request

SUBJECTS = (
    ("История", "истории"),
    ("История искусств", "истории искусств"),
    ("История костюма и моды", "истории костюма и моды"),
    ("Аудит", "аудиту"),
    ("Математика", "математике"),
    ("Физика", "физике"),
    ("Живопись", "живописи"),
    ("Живопись в костюме", "живописи в костюме"),
    ("Маркетинг", "маркетингу"),
    ("Маркетинг услуг", "маркетингу услуг"),
    ("Информатика", "инфе"),
    ("Геология", "геологии"),
    ("Инженерная геология", "инженерной геологии"),
    ("Геодезия", "геодезии"),
    ("Логистика", "логистике"),
    ("Литература", "литературе"),
    ("Квантовая механика", "квантовой механике"),
    ("Иностранный язык", "иностранному языку"),
    ("География", "геогрфия"),
    ("Материаловедение", "материаловедению"),
    ("Основы геодезии", "основам геодезии"),
    ("Аналитическая химия", "аналитической химии"),
    ("Управление персоналом", "управлению персоналом"),
    ("Биология", "биолгия"),
)


def holdout():
    for style in (0, 1):
        for i, (name, query) in enumerate(SUBJECTS):
            group = f"3/{612 + i + 30*style}"
            other, form = SUBJECTS[(i + 9) % len(SUBJECTS)]
            intro = (
                f"Сколько пар по {query} у {group} завтра?",
                f"У {group} глянь, сколько завтра пар по {query}",
            )
            yield [
                ("opening", intro[style], name, group, 1, "count"),
                ("retain", ("А на среду?", "А на пятницу?")[style], name, group, (2, 4)[style], "count"),
                ("change", f"Теперь покажи пары по {form} у {group} в четверг", other, group, 3, "day"),
                ("retain", "Сколько по этому предмету на субботу?", other, group, 5, "count"),
                ("unknown", f"Сколько пар по ксеноботанике у {group} сегодня?", None, group, 0, "count"),
                ("ambiguous", f"Покажи пары по управлению у {group} завтра", None, group, 1, "day"),
                ("clear", f"На вторник дай все пары без фильтра у {group}", "", group, 1, "day"),
            ]


TRANSFER = (
    ("Химия", "химии"),
    ("Химия полимеров", "химии полимеров"),
    ("Рисунок", "рисунку"),
    ("Правовая культура", "правовой культуре"),
    ("Электроника", "электронике"),
    ("Ресурсоведение", "ресурсоведению"),
    ("Цвет в костюме", "цвету в костюме"),
    ("Физическая химия", "физической химии"),
    ("Русский язык", "русскому языку"),
    ("Ценообразование", "ценообразованию"),
    ("Черчение", "черчению"),
    ("Психология", "психологии"),
    ("Экономика недвижимости", "экономике недвижимости"),
    ("Радиоавтоматика", "радиоавтоматике"),
    ("Интернет-маркетинг", "интернет-маркетингу"),
    ("Налоговая система", "налоговой системе"),
    ("Психология общения", "психологии общения"),
    ("Экология", "экологии"),
    ("Макроэкономика", "макроэкономике"),
    ("Картография", "картографии"),
    ("Устройство автомобилей", "устройству автомобилей"),
    ("Экономика", "экономике"),
    ("Основы микробиологии", "основам микробиологии"),
    ("Проектная деятельность", "проектной деятельности"),
)


def transfer():
    for i, (name, query) in enumerate(TRANSFER):
        group, second = f"5/{271+i}", f"6/{431+i}"
        alt, form = TRANSFER[(i + 7) % len(TRANSFER)]
        intro = (
            f"Расписание по {query} на среду для группы {group}",
            f"Что у {group} завтра по {query}?",
            f"Глянь пары по {query} в среду у {group}",
            f"Покажи, пожалуйста, у {group} пары по {query} завтра",
        )
        yield [
            ("opening", intro[i % 4], name, group, 1 if i % 2 else 2, "day"),
            ("retain", "А в четверг?", name, group, 3, "day"),
            ("retain", f"Сколько пар по нему на пятницу у {second}?", name, second, 4, "count"),
            ("retain", "А на субботу?", name, second, 5, "count"),
            ("change", f"Теперь сколько пар у {second} по {form} в среду?", alt, second, 2, "count"),
            ("retain", f"А у группы {group}?", alt, group, 2, "count"),
            ("retain", "Когда первая пара по этому предмету завтра?", alt, group, 1, "first"),
            ("clear", f"Верни всё расписание у {group} на четверг без фильтра", "", group, 3, "day"),
        ]


INDEPENDENT = (
    ("Страхование", "страхованию"),
    ("История стилей в костюме", "истории стилей в костюме"),
    ("Товарный консалтинг", "товарному консалтингу"),
    ("Специальные краны", "специальным кранам"),
    ("Оценка ценных бумаг", "оценке ценных бумаг"),
    ("Теплоснабжение", "теплоснабжению"),
    ("Товарный менеджмент", "товарному менеджменту"),
    ("Инженерная графика", "инженерной графике"),
    ("Электротехника", "электротехнике"),
    ("Этика делового общения", "этике делового общения"),
    ("Специальный рисунок", "специальному рисунку"),
    ("Статистика", "статистике"),
    ("Физическая культура", "физре"),
    ("Муляжирование", "муляжированию"),
    ("Философия", "философии"),
    ("История русской архитектуры", "истории русской архитектуры"),
    ("Газоснабжение", "газоснабжению"),
    ("Цветоведение", "цветоведению"),
    ("История моды и стиля", "истории моды и стиля"),
    ("Экономика отрасли", "экономике отрасли"),
    ("Вентиляция", "вентиляции"),
    ("Управление торговлей", "управлению торговлей"),
    ("Водоснабжение", "водоснабжению"),
    ("Финансовый менеджмент", "финансовому менеджменту"),
)


def independent():
    for i, (name, query) in enumerate(INDEPENDENT):
        group, second = f"1/{813+i}", f"2/{713+i}"
        alt, form = INDEPENDENT[(i + 11) % len(INDEPENDENT)]
        intro = (
            f"Покажи мне на завтра пары у {group} по {query}",
            f"Что там в среду по {query} у группы {group}?",
            f"У {group} на завтра какие занятия по {query}?",
            f"На среду расписание по {query} у {group}, пожалуйста",
        )
        yield [
            ("opening", intro[i % 4], name, group, 1 + i % 2, "day"),
            ("retain", "А в пятницу?", name, group, 4, "day"),
            ("retain", f"Сколько занятий по этому предмету у {second} на субботу?", name, second, 5, "count"),
            ("change", f"Сколько пар в четверг по {form} у группы {group}?", alt, group, 3, "count"),
            ("retain", "А завтра?", alt, group, 1, "count"),
            ("clear", f"Покажи у {group} на пятницу все занятия без фильтра", "", group, 4, "day"),
        ]


def evaluate(model, names, binary, legacy, build, schedule=None):
    command = [str(binary)] if binary else ["go", "run", "-buildvcs=false", "./cmd/ai-replay"]
    with subprocess.Popen(
        command + ["-catalog"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, encoding="utf-8", bufsize=1
    ) as proc:

        def send(obj):
            proc.stdin.write(json.dumps(obj, ensure_ascii=False) + "\n")

        for chain in build():
            send(dict(Messages=[x[1] for x in chain], Names=names, Legacy=legacy, Schedule=schedule))
            turns = []
            for mode, text, target, group, day, topic in chain:
                row = json.loads(proc.stdout.readline())
                while "text" in row or "catalog" in row:
                    send(parse_request(model, row))
                    row = json.loads(proc.stdout.readline())
                q = row["Query"]
                matched = row.get("Matched", [])
                if target is None:
                    options = row.get("Options", [])
                    correct = bool(row.get("Prompt")) and (
                        len(options) >= 2 if mode == "ambiguous" else not options
                    )
                    subject = correct
                else:
                    subject = row["Resolved"] and (
                        matched == [target] if target else not q["Question"]["Subject"]
                    )
                    correct = (
                        subject
                        and q["Group"] == group
                        and q["Offset"] == day
                        and (q["Question"]["Kind"] or "day") == topic
                    )
                turns.append(
                    dict(mode=mode, text=text, target=target, actual=row, subject=subject, ok=correct)
                )
            yield turns
        proc.stdin.close()
        if proc.wait():
            raise RuntimeError("dialogue simulator failed")


def metrics(chains):
    turns = [t for chain in chains for t in chain]
    report = {
        "all": [sum(t["ok"] for t in turns), len(turns)],
        "complete": [sum(all(t["ok"] for t in chain) for chain in chains), len(chains)],
    }
    for mode in ("opening", "retain", "change", "ambiguous", "unknown", "clear"):
        cases = [t for t in turns if t["mode"] == mode]
        report[mode] = [sum(t["subject"] for t in cases), len(cases)]
    report["wrong_selection"] = sum(bool(t["actual"].get("Matched")) and not t["subject"] for t in turns)
    return report


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--baseline", type=Path, required=True)
    parser.add_argument("--candidate", type=Path, required=True)
    parser.add_argument("--catalog", type=Path, required=True)
    parser.add_argument("--bridge", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--suite", choices=("holdout", "transfer", "independent"), default="holdout")
    args = parser.parse_args()
    names = json.loads(args.catalog.read_text(encoding="utf-8"))
    bank, build = {
        "holdout": (SUBJECTS, holdout),
        "transfer": (TRANSFER, transfer),
        "independent": (INDEPENDENT, independent),
    }[args.suite]
    if any(n not in names for n, _ in bank) or "Управление" in names or "Ксеноботаника" in names:
        parser.error("unexpected evaluation catalog")
    a, b = Model.load(args.baseline), Model.load(args.candidate)
    old = list(evaluate(a, names, args.bridge, True, build))
    new = list(evaluate(b, names, args.bridge, False, build))
    pairs = [(u, v) for x, y in zip(old, new, strict=True) for u, v in zip(x, y, strict=True)]
    score = dict(
        baseline=metrics(old),
        candidate=metrics(new),
        fixed=sum(not u["ok"] and v["ok"] for u, v in pairs),
        lost=sum(u["ok"] and not v["ok"] for u, v in pairs),
    )
    report = dict(
        versions=[a.version, b.version],
        catalog=hashlib.sha256(args.catalog.read_bytes()).hexdigest(),
        metrics=score,
        baseline=old,
        candidate=new,
    )
    with args.out.open("x", encoding="utf-8") as file:
        json.dump(report, file, ensure_ascii=False)
    print(score)


if __name__ == "__main__":
    main()
