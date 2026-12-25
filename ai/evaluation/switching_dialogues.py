import argparse
import hashlib
import json
from dataclasses import asdict, dataclass
from pathlib import Path

from ai.evaluation.subject_dialogues import evaluate, metrics
from ai.runtime import Model
from ai.training.corpus import normalized
from ai.training.dialogue.replay.data import State, Turn
from ai.training.dialogue.replay.engine import bridge

COURSES = (
    "археологии",
    "технологии металлов",
    "ботанике",
    "динамике машин",
    "биофизике",
    "физиологии растений",
    "механике жидкости и газа",
    "теории управления",
    "основам материаловедения",
    "гидравлике",
    "экономической географии",
    "системам автоматизации",
)


@dataclass(frozen=True)
class Message:
    text: str


def unseen():
    for k in range(72):
        a, b, d = f"3/{601+k}", f"ТС-{20+k}", f"5/{806+k}"
        x, y, z = (COURSES[(k + j) % len(COURSES)] for j in (0, 5, 9))
        turns = []

        def push(mode, text, group, date, subject, topic):
            turns.append(Turn(Message(text), mode, {}, State(group, date, subject, topic)))

        def pick(*items):
            return items[(k // 12 + k * 5 + len(turns)) % len(items)]

        push(
            "change",
            pick(
                f"Что в среду по {x} у {a}?",
                f"У {a} на среду глянь занятия по {x}",
                f"Дай пары на среду по {x} для {a}",
            ),
            a,
            2,
            x,
            "day",
        )
        push(
            "retain",
            pick(
                f"А сколько у {b} по этому же предмету на пятницу?",
                f"Пятница для {b}. Сколько у них по нему пар?",
                f"Скок пар по ней будет у {b} в пятницу?",
            ),
            b,
            4,
            x,
            "count",
        )
        push(
            "retain",
            pick(
                "А первая по нему когда начинается?",
                "С этим же предметом во сколько первая лекция?",
                "А теперь подскажи начало первой пары по ней",
            ),
            b,
            4,
            x,
            "first",
        )
        push(
            "change",
            pick(
                f"Давай у {d} на четверг последнюю пару по {y}",
                f"Во сколько в четверг последняя по {y} для {d}?",
                f"Теперь интересует конец последней лекции у {d} в четверг по {y}",
            ),
            d,
            3,
            y,
            "last",
        )
        push(
            "retain",
            pick(
                f"У {a} на завтра с тем же фильтром как?",
                f"Завтра то же по ней для {a}",
                f"А если оставить предмет, но завтра у {a}?",
            ),
            a,
            1,
            y,
            "last",
        )
        push(
            "change",
            pick(
                f"Тот же вопрос, но по {z} в субботу",
                f"Аналогично по {z} на субботу",
                f"И для субботы по {z} так же",
            ),
            a,
            5,
            z,
            "last",
        )
        prompt = pick(
            f"Что-то я запутался, по {x} или по {z}?",
            f"Не определился, по {y} либо по {x}",
            f"Погоди, то ли по {x}, то ли по {z}, не уверен",
        )
        turns.append(Turn(Message(prompt), "ask", {}, turns[-1].expected))
        push(
            "change",
            pick(
                f"Точно, сколько пар по {y} в среду у {b}?",
                f"Считаем пары у {b} по {y} на среду",
                f"В среду у {b} какое количество занятий по {y}?",
            ),
            b,
            2,
            y,
            "count",
        )
        push(
            "retain",
            pick(
                f"Теперь список занятий с тем же фильтром на пятницу у {d}",
                f"У {d} в пятницу весь список по нему покажи",
                f"Для группы {d} покажи в пятницу по этой же дисциплине все пары",
            ),
            d,
            4,
            y,
            "day",
        )
        push(
            "clear",
            pick(
                f"У {a} в четверг сколько всего пар без фильтра?",
                f"Без фильтра число занятий за четверг для {a}",
                f"Сколько пар по всем предметам в четверг у {a}?",
            ),
            a,
            3,
            "",
            "count",
        )
        push(
            "change",
            pick(
                f"Завтра когда первая пара по {x} у {b}?",
                f"Для {b} по {x} первая лекция завтра когда?",
                f"На завтра у {b} подскажи во сколько первая по {x}",
            ),
            b,
            1,
            x,
            "first",
        )
        push(
            "retain",
            pick(
                "По этому предмету на среду так же",
                "А в среду аналогично по ней",
                "И на среду тоже с этим фильтром",
            ),
            b,
            2,
            x,
            "first",
        )
        push(
            "clear",
            pick(
                f"Вернёмся к полному расписанию без фильтра для {d} на пятницу",
                f"В пятницу все занятия без фильтра для {d} давай",
                f"Мне весь день целиком по всем дисциплинам у {d} в пятницу",
            ),
            d,
            4,
            "",
            "day",
        )
        yield turns


def stats(dialogues):
    result = metrics(dialogues)
    counts = dict(multi=[0, 0], after_multi=[0, 0], recovery=[0, 0], independent=[0, 0])
    longest = 0
    for chain in dialogues:
        multi, failed, streak = False, False, 0
        for i, t in enumerate(chain):
            after = multi
            multi = bool(
                i
                and t["mode"] != "ask"
                and sum(v != chain[i - 1]["state"][k] for k, v in t["state"].items()) >= 2
            )
            for label, active in zip(counts, (multi, after, failed, not failed), strict=True):
                if active:
                    counts[label][0] += t["ok"]
                    counts[label][1] += 1
            failed = not t["ok"]
            streak = streak + 1 if failed else 0
            longest = max(longest, streak)
    return dict(result, **counts, longest=longest)


def compare(old, new):
    pairs = [(u, v) for c, d in zip(old, new, strict=True) for u, v in zip(c, d, strict=True)]
    if not all(u["text"] == v["text"] and u["state"] == v["state"] for u, v in pairs):
        raise ValueError("dialogue mismatch")
    return dict(
        baseline=stats(old),
        candidate=stats(new),
        fixed=sum(not u["ok"] and v["ok"] for u, v in pairs),
        lost=sum(u["ok"] and not v["ok"] for u, v in pairs),
    )


def main(build=unseen):
    parser = argparse.ArgumentParser()
    parser.add_argument("--baseline", type=Path, required=True)
    parser.add_argument("--candidate", type=Path, required=True)
    parser.add_argument("--bridge", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    chains = list(build())
    samples = [[(normalized(t.example.text), t.mode, asdict(t.expected)) for t in c] for c in chains]
    a, b = Model.load(args.baseline), Model.load(args.candidate)
    with bridge(args.bridge) as proc:
        old = evaluate(proc, a, chains)
        new = evaluate(proc, b, chains)
    report = dict(
        versions=[a.version, b.version],
        metrics=compare(old, new),
        baseline=old,
        candidate=new,
        corpus=hashlib.sha256(json.dumps(samples).encode()).hexdigest(),
    )
    with args.out.open("x", encoding="utf-8") as file:
        json.dump(report, file, ensure_ascii=False)
    print(report["metrics"])


if __name__ == "__main__":
    main()
