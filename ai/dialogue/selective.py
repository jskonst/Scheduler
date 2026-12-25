from ai.dialogue import tracking
from ai.model import features, network
from ai.schema import QUESTIONS, TAGS, decode

MODES = ("pass", "edit", "start", "previous")
HEADS = {
    **{"track_" + field: (*tracking.SOURCES, "initial") for field in tracking.FIELDS},
    "track_topic": ("keep", "set", "back", "initial"),
}


def initialize(size, rng):
    return network.initialize(
        size, rng, width=32, hidden=32, questions=True, actions=MODES, extra_heads=HEADS
    )


class Selective(tracking.Tracker):
    def predict(self, tokens, history):
        inputs = features.batch([self.inputs(tokens, history)])
        scores, _ = network.forward(self.params, inputs)
        action, tags, question = scores[:3]
        mode_probs = action[:, 0].mean(axis=0)
        mode = MODES[int(mode_probs.argmax())]
        values = {
            name[6:]: HEADS[name][int(score[0].argmax())]
            for name, score in zip(sorted(HEADS), scores[3:], strict=True)
        }
        source = values.pop("topic")
        topic = QUESTIONS[int(question[0].argmax())] if source == "set" else history.last
        actions = decode(tokens, ["schedule"] * len(tokens), [TAGS[i] for i in tags[:, 0].argmax(axis=1)])
        score = min(mode_probs.max(), tags.max(axis=-1).min())
        if mode == "edit":
            score = min(score, *(s.max() for s in scores[3:]))
            if source == "set":
                score = min(score, question.max())
        return dict(
            actions=actions,
            tracking=values,
            mode=mode,
            source=source,
            question=topic,
            confidence=float(score),
        )


FIELD_WORDS = {
    "group": ("групп", "номер", "поток"),
    "date": ("дат", "день", "дн", "числ"),
    "subject": ("предмет", "дисциплин"),
    "topic": ("тип", "смысл", "вопрос", "запрос", "расчет"),
}
UNDO = (
    "верн",
    "возвра",
    "восстанов",
    "предыдущ",
    "прежн",
    "прошл",
    "назад",
    "отмот",
    "откат",
    "обратн",
    "стар",
    "раньше",
    "начал",
    "перв",
    "изначал",
    "первоначал",
    "исходн",
    "перед",
)
CORRECTION = (
    "исправ",
    "поправ",
    "ошиб",
    "имел",
    "имела",
    "интерес",
    "хотел",
    "вместо",
    "неверн",
    "спрашива",
    "просил",
    "перепут",
    "пута",
    "подразумев",
    "неправил",
    "промах",
    "уточн",
)
UNRELATED = (
    "аудитор",
    "отмен",
    "преподават",
    "кабинет",
    "подпис",
    "перенес",
    "перенос",
    "задани",
    "домаш",
    "заметк",
    "задач",
    "удали",
    "добав",
    "напомин",
    "уведом",
    "включ",
    "выключ",
    "профил",
    "настройк",
    "рассыл",
    "пришли",
    "присыла",
    "запиш",
    "закаж",
    "заказ",
    "будиль",
)


def protected_fields(tokens):
    keys = [t.key for t in tokens]
    same = {"эта", "эту", "этой", "этот", "это", "текущую", "нынешней", "текущий", "текущая"}
    stable = ("остав", "сохран", "правильн", "верный", "верная", "верное")
    for i, word in enumerate(keys):
        key = next((f for f, names in FIELD_WORDS.items() if word.startswith(names)), None)
        if not key:
            continue
        left = keys[i - 1] if i else ""
        right = keys[i + 1] if i + 1 < len(keys) else ""
        after = " ".join(keys[i + 1 : i + 3])
        before = " ".join(keys[max(0, i - 2) : i])
        if (
            left in same
            or right in same
            or left.startswith(stable)
            or right.startswith(stable)
            or after in ("тот же", "та же", "то же", "как есть", "без изменений")
            or any(s.startswith(("не меня", "не трог", "не возвращ", "не откат")) for s in (before, after))
        ):
            yield key


def resolve(previous, branch, tokens, history):
    if not history or not history.topics or history.pending or previous.get("conflict"):
        return previous
    if previous.get("relation") in ("detail", "repair") or len(previous["actions"]) != 1:
        return previous
    prior = previous["actions"][0]
    original = {s["name"] for s in prior["slots"]}
    if prior["intent"] not in ("schedule", "next_lesson", "unknown") or original - set(tracking.FIELDS):
        return previous
    words = {t.key for t in tokens}
    if words & {"либо", "или", "между", "никогда", "сдавать"} or any(w.startswith(UNRELATED) for w in words):
        return previous
    named = {k for k, stems in FIELD_WORDS.items() if any(w.startswith(stems) for w in words)}
    undo = any(w.startswith(UNDO) for w in words)
    fix = bool(
        words & {"нет", "ошибка", "виду", "вообще-то", "погоди", "стоп", "остальное", "только"}
        or any(w.startswith(CORRECTION) for w in words)
    )
    if not (undo or fix or named or "по" in words):
        return previous
    p = branch.predict(tokens, history)
    mode, score = p["mode"], p["confidence"]
    if mode == "pass" or score < 0.72:
        return previous
    slots, fields, source = p["actions"][0]["slots"], p["tracking"], p["source"]
    topic, index, topic_index = p["question"], 0, 0
    if mode in ("previous", "start"):
        if (
            len(history.topics) < 2
            or slots
            or original
            or not undo
            or score < 0.84
            or not any(
                w.startswith(
                    (
                        "сообщен",
                        "вопрос",
                        "запрос",
                        "диалог",
                        "бесед",
                        "переписк",
                        "разговор",
                        "ответ",
                        "шаг",
                        "реплик",
                        "спрашивал",
                        "начинали",
                        "начали",
                        "началось",
                        "стартовали",
                    )
                )
                for w in words
            )
        ):
            return previous
        if mode == "previous" and not any(
            w.startswith(("предыду", "прошл", "предпослед", "шаг", "перед")) for w in words
        ):
            return previous
        if any(
            w.startswith(
                (
                    "пар",
                    "занят",
                    "подсч",
                    "окон",
                    "окн",
                    "перерыв",
                    "обед",
                    "количеств",
                    "врем",
                    "предмет",
                    "групп",
                    "дат",
                    "день",
                    "дисципл",
                )
            )
            for w in words
        ):
            return previous
        index = 1 if mode == "previous" else len(history.topics) - 1
        fields = dict.fromkeys(tracking.FIELDS, "keep")
        topic, relation, label = history.topics[index], "carry", "restore"
    else:
        anchor = None
        if undo and len(prior["slots"]) == 1 and words & {"до", "перед"}:
            slot = prior["slots"][0]
            key = slot["name"]
            prefix = [t.key for t in tokens if t.end <= slot["start"]]
            if (
                key in ("date", "group")
                and key in named
                and prefix
                and prefix[-1] in ("до", "перед")
                and fields[key] in ("back", "set")
                and source == "keep"
            ):
                anchor = key
                fields[key], slots = "set", prior["slots"]
        if not tracking.consistent(slots, fields, tokens, branch.vocab, prior["slots"]):
            return previous
        if any(fields[k] != "set" for k in original & {"group", "date"}):
            return previous
        if anchor:
            fields[anchor] = "before"
        for key in protected_fields(tokens):
            if key == "topic":
                source, topic = "keep", history.last
            elif fields[key] in ("initial", "back", "reset"):
                fields[key] = "keep"
        past = {k for k, v in {**fields, "topic": source}.items() if v in ("back", "initial")}
        if anchor:
            past.add(anchor)
        if past:
            if not undo or not past.issubset(named) or words & {"неделю", "недели", "неделе"}:
                return previous
            if source == "set" or ("не" in words and words & {"вернуть", "возвращай", "откатывай"}):
                return previous
            if "initial" in fields.values() and words & {"пару", "занятие", "пара", "занятий", "пары"}:
                return previous
            if source in ("back", "initial"):
                if not any(w.startswith(("тип", "смысл", "суть", "вид")) or w == "сам" for w in words):
                    return previous
                topic_index = (
                    len(history.topics) - 1
                    if source == "initial"
                    else next((i for i, v in enumerate(history.topics) if v != history.last), 0)
                )
                if not topic_index:
                    return previous
                topic = history.topics[topic_index]
            relation = "carry" if source == "keep" else "follow"
            label = "partial" if relation == "carry" else "refine"
        elif source == "set":
            if (
                not fix
                or score < 0.89
                or slots
                or previous.get("confidence") == 0
                or previous.get("relation") == "follow"
                or (previous.get("reliability") or 0) >= 0.9
                or any(v != "keep" for v in fields.values())
            ):
                return previous
            relation, label = "follow", "refine"
        elif (
            history.subject_active
            and all(fields[k] == "set" for k in ("group", "date"))
            and fields["subject"] == "keep"
            and words & {"ней", "нему"}
            and "по" in words
            and score >= 0.88
            and previous.get("question") == history.last
        ):
            relation, label = "carry", "carry"
        elif slots:
            if score < 0.86 or len(slots) != 1 or not (fix or "subject" in named):
                return previous
            if any(v not in ("keep", "set") for v in fields.values()):
                return previous
            relation, label = "carry", "repair"
        elif (
            fields == dict(group="keep", date="keep", subject="reset") and "subject" in named and score >= 0.9
        ):
            if not words & {"без", "всем", "все", "убери", "забудь"}:
                return previous
            relation, label = "carry", "repair"
        else:
            return previous
    if topic in ("current", "next"):
        return previous
    if topic in ("gaps", "lunch"):
        if fields["subject"] not in ("reset", "keep"):
            return previous
        fields["subject"] = "reset"
    result = dict(
        schema=previous["schema"],
        version=previous["version"],
        actions=[dict(p["actions"][0], slots=slots)],
        confidence=score,
        question=topic,
        question_confidence=score,
        tracking=fields,
        relation=relation,
        transition=label,
    )
    if index:
        result["reference"] = index + 1
    if topic_index:
        result["topic_reference"] = topic_index + 1
    return result
