import random
from dataclasses import dataclass

from ai.training.corpus import DATA, normalized
from ai.training.dialogue.history.rollout import held_out


@dataclass(frozen=True)
class Case:
    text: str
    hint: str
    names: tuple[str, ...]
    scheduled: tuple[str, ...]
    target: str
    kind: str

    def request(self):
        return dict(Text=self.text, Subject=self.hint, Names=self.names, Scheduled=self.scheduled)


REQUESTS = (
    "дай пары",
    "дай список",
    "подкинь расписание",
    "назови пары",
    "перечисли все занятия",
    "выведи список",
    "сосчитай занятия",
    "распиши день",
    "скинь лекции",
    "уточни начало",
    "проверь первую",
    "глянем последнюю",
    "стоит что-нибудь",
    "дайте план",
    "скажи пожалуйста",
)
DATES = ("в среду", "в пятницу", "завтра", "сегодня", "в субботу", "в четверг")
SHORT = (
    ("Акустика", "акустике"),
    ("История", "истории"),
    ("Геометрия", "геометрии"),
    ("Логика", "логике"),
    ("Этика", "этике"),
    ("Динамика", "динамике"),
    ("Прочность", "прочности"),
    ("Физика", "физике"),
    ("Информатика", "информатике"),
    ("Алгебра", "алгебре"),
)
RELATED = (
    "производства",
    "машин",
    "измерений",
    "состояния",
    "транспорта",
    "автомобилей",
    "изделий",
    "управления",
    "сооружений",
    "механизмов",
    "инфраструктуры",
    "дизайна",
    "оборудования",
    "предприятия",
    "качества",
    "товаров",
    "данных",
    "зданий",
    "связи",
    "систем",
    "автоматизации",
    "топлива",
    "поверхностей",
    "ресурсов",
    "переработки",
    "безопасности",
    "энергии",
    "электроники",
    "проектирования",
)


def courses(dev):
    path = DATA / "dialogue" / "subjects" / ("grounding_dev.txt" if dev else "grounding.txt")
    return [line.split("|") for line in path.read_text(encoding="utf-8").splitlines() if line]


def generate(seed, count, dev=False):
    rng = random.Random(seed)
    pick = rng.choice
    bank = courses(dev)
    forms = (
        ("поищи занятия", "чекни план", "расскажи про пары", "стоят лекции", "найди расписание")
        if dev
        else REQUESTS
    )
    for _ in range(count):
        name, query, extra = pick(bank)
        base = " ".join(name.split()[:2])
        short = " ".join(query.split()[:2])
        variant = base + " " + extra
        unrelated = rng.sample([n for n, _, _ in bank if n != name], 4)
        one, declined = pick(SHORT[-2:] if dev else SHORT[:-2])
        if rng.random() < 0.5:
            subject, phrase = name, query
        else:
            subject, phrase = one, declined
        group = f"{rng.randint(1, 6)}/{rng.randint(101, 999)}"
        date = pick(DATES)
        prefix = pick(("а", "кстати", "тогда", "давай", "на этот раз", "снова", "окей", "теперь", "слушай"))
        head = pick(
            ("сколько занятий", "когда первая", "последняя", "ещё раз", "так же", "покажи пары", "то же")
        )
        suffix = pick(forms)
        tail = f"у {group} {date}"
        other = unrelated[: rng.randrange(4)]
        repeats = rng.randint(1, 3)

        def case(kind, body, hint, names, lessons, target):
            options = list(dict.fromkeys(names + unrelated))
            rng.shuffle(options)
            return Case(f"{prefix} {body} {tail}", hint, tuple(options), tuple(lessons), target, kind)

        titles = [name, variant, one]
        hint = pick((phrase, phrase + " " + suffix.split()[0], phrase.split()[0]))
        title_with_prefix = "Основы дисциплины " + subject
        yield case(
            "nested",
            f"по {phrase} {suffix}",
            hint,
            [subject, title_with_prefix],
            [title_with_prefix],
            subject,
        )
        yield case(
            "full",
            f"{head} по {query}",
            pick((query, short, query.split()[-1])),
            titles,
            [name] + other,
            name,
        )
        yield case("absent", f"{head} по {query}", query, titles, [variant] + other, name)
        yield case("empty", f"{head} по {query}", query, titles, [], name)
        yield case("tail", f"по {phrase} {suffix}", hint, titles, [subject] * repeats + other, subject)
        yield case("tail_absent", f"по {phrase} {suffix}", hint, titles, other, subject)
        yield case("qualifier", f"{head} по {short} океана", short, titles, [name], "")
        yield case("compound", f"по {name} {suffix}", name, titles, [variant], name)
        yield case("weak", f"{head} по {query.split()[0]}", query.split()[0], [name], [name], "")
        if all(len(w) > 2 for w in short.split()):
            query_text = f"{head} по {short}"
            yield case("in_schedule", query_text, short, [name], [name] * repeats + other, name)
            yield case("not_scheduled", query_text, short, [name], other, "")
            yield case("ambiguous", query_text, short, [name, variant], [name], "")
            yield case("both", query_text, short, [name, variant], [name, variant], "")
            yield case("explicit", query_text, short, [base, name], [name], base)
            crowded = [name] + [
                base.split()[0] + " " + word
                for word in rng.sample(RELATED, rng.randint(8, 26))
                if word != base.split()[1]
            ]
            fragment = pick(short.split())
            yield case("clipped", query_text, fragment, crowded, [name] * repeats, name)
            yield case("clipped_absent", query_text, fragment, crowded, [], "")
            yield case("long", f"по {short} {suffix}", short, crowded, [name] + other, name)
            nested = "Введение в дисциплину " + base
            yield case("related", query_text, short, [name, nested], [name], name)
            yield case("related_both", query_text, short, [name, nested], [name, nested], "")


def dataset(seed, count, dev=False, exclude=()):
    excluded = held_out() | set(exclude)
    return [case for case in generate(seed, count, dev) if normalized(case.text) not in excluded]
