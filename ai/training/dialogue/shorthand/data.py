import json
import random
import subprocess
from dataclasses import dataclass

from ai.training.corpus import normalized

SCHOOLS = ("ivgpu", "ispu", "isuct")
DEV = {
    "Дискретная математика",
    "Теоретическая механика",
    "Электроснабжение",
    "Коллоидная химия",
    "Архитектурное проектирование",
    "Английский язык",
    "Информатика",
    "Статистика",
    "Теплотехника",
    "Управление персоналом",
}
TRAIN_PAIRS = (
    ("Линейное программирование", "Лазерная печать"),
    ("Архитектура вычислительных систем", "Анализ временных сигналов"),
    ("Строительная физика", "Социальная философия"),
    ("Организация и планирование производства", "Основы прикладного проектирования"),
    ("Цифровая электроника", "Цифровая экономика"),
    ("Теория управления", "Технологическое управление"),
    ("Основы технического перевода", "Охрана труда персонала"),
    ("Гидравлика и пневматика", "Государство и право"),
    ("Интегральное исчисление", "Искусственный интеллект"),
    ("Вычислительная геометрия", "Векторная графика"),
)
DEV_PAIRS = (
    ("Методы оптимизации", "Микроволновая оптика"),
    ("Механика жидкости и газа", "Монтаж железобетонных галерей"),
    ("Основы и методы анализа", "Организация международного аудита"),
    ("Спортивная медицина", "Сварочные материалы"),
)
PATTERNS = (
    "а по {} завтра во сколько начало",
    "чё там по {} у нас",
    "сколько занятий по {}",
    "пары по {} плиз",
    "найди {} на пятницу",
    "по {} покажи",
    "сегодня {} будет",
    "пацаны спрашивают когда {}",
    "расписание по {} у меня в четверг",
    "а про {}",
    "какая аудитория по {}",
    "по {} вторая смена есть",
    "утром по {} сколько пар",
)
HELD = ("про {} расскажешь на среду", "блин когда уже {}", "мне бы по {} глянуть занятия")


@dataclass(frozen=True)
class Case:
    text: str
    hint: str
    names: tuple
    scheduled: tuple
    university: str
    target: str
    kind: str

    def request(self):
        return dict(
            Shorthand=True,
            Text=self.text,
            Subject=self.hint,
            Names=self.names,
            Scheduled=self.scheduled,
            University=self.university,
        )


def lexicon(bridge=None):
    cmd = [str(bridge)] if bridge else ["go", "run", "-buildvcs=false", "./cmd/ai-catalog"]
    return json.loads(subprocess.check_output([*cmd, "-lexicon"], encoding="utf-8"))


def transpose(rng, text):
    options = [i for i in range(len(text) - 1) if text[i] != text[i + 1]]
    i = rng.choice(options)
    return text[:i] + text[i + 1] + text[i] + text[i + 2 :]


def dataset(vocab, seed, size, dev=False, exclude=()):
    rng = random.Random(seed)
    entries = [e for e in vocab if (e["Title"] in DEV) == dev]
    pairs = DEV_PAIRS if dev else TRAIN_PAIRS
    names = sorted({e["Title"] for e in entries} | {t for pair in pairs for t in pair})
    result, seen = [], set()
    for _ in range(size * 5):
        if len(result) == size:
            return result
        school = rng.choice(SCHOOLS)
        kind = rng.choice(
            (
                "alias",
                "alias",
                "typo",
                "local",
                "scope",
                "prefix",
                "blend",
                "blend",
                "initials",
                "collision",
                "collision",
                "dotted",
            )
        )
        extra = []
        if kind == "scope":
            scope, hint, target = rng.choice(
                (
                    (
                        ("isuct", "коллоидке", "Коллоидная химия"),
                        ("ivgpu", "архпра", "Архитектурное проектирование"),
                    )
                    if dev
                    else (
                        ("ispu", "релейке", "Релейная защита и автоматика"),
                        ("ivgpu", "конструшка", "Конструирование одежды"),
                        ("isuct", "органичке", "Органическая химия"),
                        ("ivgpu", "инжухе", "Инженерная графика"),
                    )
                )
            )
            school = rng.choice([s for s in SCHOOLS if s != scope])
        elif kind in ("blend", "initials", "collision", "dotted"):
            target, other = rng.sample(rng.choice(pairs), 2)
            words = target.lower().replace(" и ", " ").split()
            if kind == "collision" and [w[0] for w in words] != [
                w[0] for w in other.lower().replace(" и ", " ").split()
            ]:
                raise ValueError("different initials")
            if kind == "blend":
                if len(words) != 2:
                    continue
                hint = words[0][: rng.randint(3, 5)] + words[1][: rng.randint(3, 5)]
                hint += rng.choice(("", "", "у", "а"))
            else:
                hint = ("." if kind == "dotted" else "").join(w[0] for w in words).upper()
                if kind == "collision":
                    extra.append(other)
        else:
            entry = rng.choice(entries)
            scope, target = entry["University"], entry["Title"]
            hint = rng.choice(entry["Forms"].split())
            if kind == "prefix":
                hint = target.lower()[: rng.randint(3, 6)] + "щщ"
            elif kind == "local" and not scope:
                continue
            else:
                school = scope or school
                if kind == "typo":
                    if len(hint) < 5:
                        continue
                    hint = transpose(rng, hint)
        if normalized(hint) in exclude:
            continue
        choices = [target, *extra]
        others = [t for t in names if t not in choices and (kind not in ("initials", "dotted") or t != other)]
        choices.extend(rng.sample(others, rng.randint(2, min(len(others), 10))))
        rng.shuffle(choices)
        scheduled = rng.sample(choices, rng.randint(0, len(choices)))
        if kind == "collision" and rng.random() < 0.75:
            scheduled = [target]
        if kind in ("collision", "prefix", "scope"):
            target = ""
        text = rng.choice(HELD if dev else PATTERNS).format(hint)
        item = Case(text, hint, tuple(choices), tuple(scheduled), school, target, kind)
        key = (normalized(text), school, tuple(sorted(choices)), tuple(sorted(scheduled)))
        if key not in seen:
            seen.add(key)
            result.append(item)
    raise ValueError("insufficient distinct examples")
