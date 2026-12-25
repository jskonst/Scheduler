from ai.dialogue.audit.resolve import DATE_WORDS
from ai.dialogue.resume import BLOCK, RETURN

TOPICS = frozenset({"count", "first", "last", "day"})
LINK = (
    "тако",
    "таки",
    "така",
    "таку",
    "эти",
    "этой",
    "этому",
    "указан",
    "упом",
    "перечисл",
    "списк",
    "дисциплин",
    "предмет",
    "предыдущ",
    "раньш",
    "прошл",
    "прежн",
    "тех",
    "тот",
    "ответ",
    "вопрос",
)
PAST = (
    "раньш",
    "прошл",
    "прежн",
    "предыдущ",
    "стар",
    "спрашива",
    "обсужда",
    "насчит",
    "был",
    "получил",
    "вышло",
)
UNRELATED = (
    *BLOCK,
    "учител",
    "препод",
    "файл",
    "настрой",
    "аудитор",
    "отправ",
    "кабинет",
    "писать",
    "подел",
    "переимен",
    "предупр",
    "привяз",
    "домаш",
    "измен",
    "сохра",
    "уведом",
    "задани",
    "перерыв",
    "обед",
    "минут",
    "экзамен",
    "исправ",
    "передвин",
    "перепут",
    "друг",
    "следом",
    "следующ",
    "текущ",
    "ближайш",
    "окон",
    "окн",
)


def resolve(result, model, tokens, history):
    if (
        not history.last
        or history.pending
        or history.evidence
        or len(tokens) > 22
        or any(result.get(key) for key in ("audit", "conflict", "origin"))
        or result.get("review") not in (None, "", "accept")
        or len(result["actions"]) != 1
        or result["actions"][0]["intent"] not in {"unknown", "schedule", "next_lesson"}
    ):
        return result
    words = [token.key for token in tokens]
    if any(
        "0" in w
        or w
        in {"или", "либо", "не", "нет", "кто", "кого", "где", "сейчас", "здесь", "вместо", "после", "потом"}
        or w.startswith(DATE_WORDS + UNRELATED)
        for w in words
    ):
        return result
    phrase = " ".join(words)
    if (
        "сразу за" in phrase
        or ("до" in words and ("с" in words or "со" in words))
        or result.get("relation") == "detail"
    ):
        return result
    past = any(w.startswith(RETURN + PAST) for w in words) or "еще раз" in phrase or "до этого" in phrase
    link = any(
        w.startswith(LINK)
        or (w in {"них", "их", "они", "ним", "нему", "нее", "ней", "нем"} and (i == 0 or words[i - 1] != "у"))
        for i, w in enumerate(words)
    )
    if not past and not link and "без фильтра" not in phrase:
        return result
    if any(
        a.startswith(("последн", "перв")) and b.startswith(("вопрос", "запрос", "сообщен", "тем"))
        for a, b in zip(words, words[1:])
    ):
        return result
    prediction = model.predict(tokens, history)
    kind = prediction["question"]
    mode = prediction["relation"]
    agreement = (
        mode == "follow" and result.get("question") == kind and result.get("question_confidence", 0) >= 0.9
    )
    threshold = 0.8 if agreement else 0.85
    if (
        kind not in TOPICS
        or min(prediction["confidence"], prediction["question_confidence"]) < threshold
        or prediction["actions"][0]["slots"]
    ):
        return result
    answer = dict(schema=result["schema"], version=result["version"], **prediction)
    if result.get("review") and mode != "new":
        return result
    if mode == "recall":
        ref = prediction["reference"]
        if (
            past
            and history.topics.count(kind) == 1
            and 2 <= ref <= len(history.topics)
            and history.topics[ref - 1] == kind
        ):
            return answer
        return result
    clear = any(
        cue in phrase
        for cue in (
            "без фильтр",
            "без привязк",
            "всем предмет",
            "всеми предмет",
            "всем дисциплин",
            "все дисциплины",
            "все предметы",
            "любой предмет",
        )
    )
    tracking = result.get("tracking") or {}
    if mode == "follow" and result.get("relation") == "recall":
        return result
    if (
        mode == "follow"
        and tracking.get("subject") == "keep"
        and result.get("relation") == "follow"
        and min(result.get("confidence", 0.0), result.get("question_confidence", 0.0)) >= 0.9
    ):
        return result
    if (mode == "follow" and link and not clear) or (mode == "new" and clear):
        if any(s["name"] in ("date", "group") for s in result["actions"][0]["slots"]):
            return result
        if mode == "follow" and any(
            w == "по"
            and after not in ("ней", "нему", "этому", "данному", "той", "этой", "тому", "времени", "порядку")
            for w, after in zip(words, words[1:])
        ):
            return result
        answer["relation"] = "follow"
        answer["tracking"] = dict(group="keep", date="keep", subject="reset" if clear else "keep")
        return answer
    return result
