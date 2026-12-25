import argparse
import hashlib
import json
from pathlib import Path

from ai.evaluation.catalog_dialogues import evaluate, holdout, independent, metrics, transfer
from ai.runtime import Model

NAMES = (
    ("Автомобильные перевозки", "автомобильным перевозкам"),
    ("Архитектура зданий", "архитектуре зданий"),
    ("Бизнес-планирование", "бизнес-планированию"),
    ("Геоэкология", "геоэкологии"),
    ("Землеустройство", "землеустройству"),
    ("Искусствоведение", "искусствоведению"),
    ("Декоративная живопись", "декоративной живописи"),
    ("Компьютерная графика", "компьютерной графике"),
    ("Моделирование систем", "моделированию систем"),
    ("Городские улицы и дороги", "городским улицам и дорогам"),
    ("Ландшафтоведение", "ландшафтоведению"),
    ("Политология", "политологии"),
    ("Рекламная деятельность", "рекламной деятельности"),
    ("Конструирование одежды", "конструированию одежды"),
    ("Микроэкономика", "микроэкономике"),
    ("Налоги и налогообложение", "налогам и налогообложению"),
)


UNSEEN = (
    ("Большие данные", "большим данным"),
    ("Костюмографика", "костюмографике"),
    ("Живопись в архитектуре", "живописи в архитектуре"),
    ("Общая композиция", "общей композиции"),
    ("Общая электротехника", "общей электротехнике"),
    ("Обществознание", "обществознанию"),
    ("Конфликт-менеджмент", "конфликт-менеджменту"),
    ("Основания и фундаменты", "основаниям и фундаментам"),
    ("Основы веб-технологий", "основам веб-технологий"),
    ("Прикладная механика", "прикладной механике"),
    ("Силовые агрегаты", "силовым агрегатам"),
    ("Сервисная деятельность", "сервисной деятельности"),
    ("Строительная механика", "строительной механике"),
    ("Строительные материалы", "строительным материалам"),
    ("Таможенная экспертиза", "таможенной экспертизе"),
    ("Химия окружающей среды", "химии окружающей среды"),
)


def unseen():
    for style, topic in enumerate(("day", "count", "first", "last")):
        for i, (name, form) in enumerate(UNSEEN):
            k = 16 * style + i
            group = f"3/{802+k}" if i % 2 else f"ТЛ-{12+k}"
            other = f"5/{322+k}"
            new, change = UNSEEN[(i + 3) % len(UNSEEN)]
            phrase = (
                (
                    f"Можно мне на четверг расписание по {form} для {group}?",
                    f"Что там завтра за занятия у группы {group} по {form}?",
                    f"Чё там у {group} по {form} в четверг будет?",
                    f"Завтра по {form} какие у {group} пары стоят?",
                ),
                (
                    f"Для {group} по {form} в четверг сколько пар насчитал?",
                    f"Скажи пж сколько всего лекций у {group} по {form} завтра",
                    f"Скок у группы {group} пар в четверг по {form} получается?",
                    f"Хочу узнать число занятий по {form} завтра у {group}",
                ),
                (
                    f"У {group} с какой пары в четверг стартуем по {form}?",
                    f"Первая лекция у {group} по {form} завтра во сколько будет?",
                    f"Мне бы узнать когда в четверг первая пара у {group} по {form}",
                    f"Завтра у группы {group} по {form} какое занятие первое?",
                ),
                (
                    f"На четверг подскажешь конец последней пары по {form} у {group}?",
                    f"Последнее занятие завтра по {form} у {group} во сколько?",
                    f"В четверг когда у {group} по {form} заканчивается последняя пара?",
                    f"Глянешь у {group} на завтра последнюю пару по {form}?",
                ),
            )[style][i % 4]
            yield [
                ("opening", phrase, name, group, 3 if i % 2 == 0 else 1, topic),
                ("retain", "А если в среду?", name, group, 2, topic),
                ("retain", f"И для {other}?", name, other, 2, topic),
                ("change", f"Покажи расписание на пятницу по {change} у {other}", new, other, 4, "day"),
                ("retain", "Сколько по этому предмету занятий в четверг?", new, other, 3, "count"),
                (
                    "clear",
                    f"Покажи все пары у {group} на завтра без фильтра по предмету",
                    "",
                    group,
                    1,
                    "day",
                ),
            ]


def casual_cases():
    return (
        ("day", "Че там на завтра по геодезии, глянь пж", "Геодезия", "геодезии", "", 1),
        (
            "count",
            "Слушай а завтра у меня по истории России скок пар будет?",
            "История России",
            "истории россии",
            "",
            1,
        ),
        ("first", "Мне завтра ко скольки на маркетинг?", "Маркетинг", "маркетинг", "", 1),
        ("last", "А в четверг последняя по физике во сколько?", "Физика", "физике", "", 3),
        ("day", "кинь плиз что стоит в среду по охране труда", "Охрана труда", "охране труда", "", 2),
        ("count", "На среду сколько мне поставили пар по экологии?", "Экология", "экологии", "", 2),
        ("first", "Подскажи на четверг начало первой пары по рисунку", "Рисунок", "рисунку", "", 3),
        ("last", "Хочу понять когда я завтра освобожусь с химии", "Химия", "химии", "", 1),
        ("day", "Что в четверг по инфе у нас вообще есть?", "Информатика", "инфе", "", 3),
        (
            "count",
            "У нас по инженерной графике в среду много занятий?",
            "Инженерная графика",
            "инженерной графике",
            "",
            2,
        ),
        (
            "first",
            "Глянь, в среду во сколько у меня первая по литературе?",
            "Литература",
            "литературе",
            "",
            2,
        ),
        (
            "last",
            "Во сколько завтра кончится последняя пара по экономике у нас?",
            "Экономика",
            "экономике",
            "",
            1,
        ),
        ("day", "Я из 4/674, чё там у нас завтра по черчению", "Черчение", "черчению", "4/674", 1),
        ("count", "Блин скок лекций в четверг по биологии у ЦТ-22", "Биология", "биологии", "ЦТ-22", 3),
        (
            "first",
            "У 2/771 в среду по психологии общения когда первая пара будет",
            "Психология общения",
            "психологии общения",
            "2/771",
            2,
        ),
        (
            "last",
            "Для БК-45 конец последней лекции по статистике на завтра нужен",
            "Статистика",
            "статистике",
            "БК-45",
            1,
        ),
        ("day", "Эй посмотри на среду для 1/492 пары по живописи", "Живопись", "живописи", "1/492", 2),
        ("count", "Посчитаешь пары у БП-37 по математике на завтра?", "Математика", "математике", "БП-37", 1),
        (
            "first",
            "Первая пара по социологии у 3/671 в четверг когда там",
            "Социология",
            "социологии",
            "3/671",
            3,
        ),
        (
            "last",
            "На среду для 6/553 глянь пж последнюю пару по физре",
            "Физическая культура",
            "физре",
            "6/553",
            2,
        ),
        ("day", "Чо по занятиям по логистике завтра у ВП-16?", "Логистика", "логистике", "ВП-16", 1),
        ("count", "А можно число пар за четверг у 4/837 по философии?", "Философия", "философии", "4/837", 3),
        (
            "first",
            "Когда завтра по общей композиции у ДТ-17 самое первое занятие",
            "Общая композиция",
            "общей композиции",
            "ДТ-17",
            1,
        ),
        (
            "last",
            "У 5/711 в четверг по электронике самая последняя во сколько будет?",
            "Электроника",
            "электронике",
            "5/711",
            3,
        ),
    )


def casual():
    for i, (topic, phrase, name, _, group, day) in enumerate(casual_cases()):
        other = f"1/{705+i}"
        yield [
            ("opening", phrase, name, group, day, topic),
            ("retain", "а в пятницу?", name, group, 4, topic),
            ("retain", f"а у {other}?", name, other, 4, topic),
            ("clear", f"Давай без фильтра всё расписание у {other} на завтра", "", other, 1, "day"),
        ]


def fresh():
    for style, topic in enumerate(("day", "count", "first", "last")):
        for i, (name, form) in enumerate(NAMES):
            k = 16 * style + i
            group = f"1/{568+k}" if i % 3 else f"МТ-{22+k}"
            other = f"6/{577+k}"
            new, change = NAMES[(i + 7) % len(NAMES)]
            phrase = (
                (
                    f"Расписание у {group} по {form} на завтра, плиз",
                    f"Что у {group} в среду по {form}, подскажешь?",
                    f"На завтра глянь какие пары по {form} у группы {group}",
                    f"У {group} в среду что вообще по {form}?",
                ),
                (
                    f"А у {group} завтра много занятий по {form}?",
                    f"Сосчитай-ка все пары по {form} в среду для {group}",
                    f"Подскажи сколько завтра у {group} будет пар по {form}",
                    f"В среду по {form} у группы {group} сколько всего пар выходит?",
                ),
                (
                    f"Какая пара по {form} первая завтра у {group}?",
                    f"С какой пары по {form} начнёт в среду группа {group}?",
                    f"У {group} завтра первая пара по {form} во сколько начнётся?",
                    f"Когда в среду у {group} самое первое занятие по {form}?",
                ),
                (
                    f"Завтра у {group} во сколько последняя пара по {form} закончится?",
                    f"Мне для {group} на среду нужна последняя пара по {form}",
                    f"Подскажи последнюю лекцию у {group} по {form} на завтра",
                    f"По {form} какая у {group} пара в среду будет последней?",
                ),
            )[style][i % 4]
            yield [
                ("opening", phrase, name, group, 1 + i % 2, topic),
                ("retain", "А на пятницу?", name, group, 4, topic),
                ("retain", f"А у {other}?", name, other, 4, topic),
                ("retain", "Сколько пар по этому предмету на субботу?", name, other, 5, "count"),
                ("change", f"Теперь покажи у {group} в четверг пары по {change}", new, group, 3, "day"),
                ("retain", "А завтра?", new, group, 1, "day"),
                ("clear", f"Давай у {group} без фильтра всё расписание на среду", "", group, 2, "day"),
            ]


def legacy():
    for build in (holdout, transfer, independent):
        yield from build()


def score(model, names, binary, build):
    result = list(evaluate(model, names, binary, False, build))
    stats = metrics(result)
    stats["consecutive"] = sum(not u["ok"] and not v["ok"] for c in result for u, v in zip(c, c[1:]))
    stats["first_two_fail"] = sum(not c[0]["ok"] and not c[1]["ok"] for c in result)
    stats["opening_ok"] = sum(c[0]["ok"] for c in result)
    for chain, rows in zip(build(), result, strict=True):
        for (_, _, _, group, date, kind), row in zip(chain, rows, strict=True):
            row["expected"] = dict(group=group, date=date, kind=kind)
    stats["intent"] = sum(
        c[0]["actual"]["Resolved"]
        and (c[0]["actual"]["Query"]["Question"]["Kind"] or "day") == c[0]["expected"]["kind"]
        for c in result
    )
    if build in (fresh, unseen, casual):
        forms = dict(NAMES if build is fresh else UNSEEN)
        if build is casual:
            forms = {name: form for _, _, name, form, _, _ in casual_cases()}
        for chain in result:
            row = chain[0]
            text = row["text"]
            parsed = model.parse(text)
            slots = [
                text[s["start"] : s["end"]].casefold()
                for a in parsed["actions"]
                for s in a["slots"]
                if s["name"] == "subject"
            ]
            intent = (
                parsed.get("question", "")
                if parsed["confidence"] >= 0.7 and parsed.get("question_confidence", 0) >= 0.7
                else ""
            )
            row["raw"] = dict(
                subjects=slots,
                intent=intent,
                correct_subject=(parsed["confidence"] >= 0.7 and slots == [forms[row["target"]]]),
            )
        stats["raw_subject"] = sum(c[0]["raw"]["correct_subject"] for c in result)
        stats["raw_intent"] = sum(c[0]["raw"]["intent"] == c[0]["expected"]["kind"] for c in result)
    return stats, result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--baseline", type=Path, required=True)
    parser.add_argument("--candidate", type=Path, required=True)
    parser.add_argument("--bridge", type=Path)
    parser.add_argument("--catalog", type=Path, required=True)
    suite = parser.add_mutually_exclusive_group()
    suite.add_argument("--legacy", action="store_true")
    suite.add_argument("--unseen", action="store_true")
    suite.add_argument("--casual", action="store_true")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    build = legacy if args.legacy else unseen if args.unseen else casual if args.casual else fresh
    names = json.loads(args.catalog.read_text(encoding="utf-8"))
    chains = list(build())
    if not {t[2] for c in chains for t in c if t[2]} <= set(names):
        parser.error("unexpected university catalog")
    a, b = Model.load(args.baseline), Model.load(args.candidate)
    x, old = score(a, names, args.bridge, build)
    y, new = score(b, names, args.bridge, build)
    pairs = [(u["ok"], v["ok"]) for c, d in zip(old, new, strict=True) for u, v in zip(c, d, strict=True)]
    stats = dict(
        baseline=x,
        candidate=y,
        fixed=sum(not u and v for u, v in pairs),
        lost=sum(u and not v for u, v in pairs),
    )
    report = dict(
        versions=[a.version, b.version],
        metrics=stats,
        baseline=old,
        candidate=new,
        corpus=hashlib.sha256(json.dumps(chains).encode()).hexdigest(),
        catalog=hashlib.sha256(args.catalog.read_bytes()).hexdigest(),
    )
    with args.out.open("x", encoding="utf-8") as file:
        json.dump(report, file, ensure_ascii=False)
    print(stats)


if __name__ == "__main__":
    main()
