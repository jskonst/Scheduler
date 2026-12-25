from ai.dialogue.audit.resolve import DATE_WORDS

NOT_NAMES = {
    "а",
    "кто",
    "что",
    "где",
    "когда",
    "как",
    "кому",
    "чей",
    "какой",
    "какая",
    "какие",
    "мой",
    "наша",
    "найди",
    "у",
    "к",
    "по",
    "покажи",
    "преподаватель",
    "доцент",
    "профессор",
    "расписание",
    "занятия",
    "пары",
    "привет",
    "проверь",
    "препод",
    "лектор",
    "скажи",
    "посмотри",
    "подскажи",
    "есть",
    "пожалуйста",
    "сколько",
    "в",
    "на",
    "за",
    "это",
    "сейчас",
    "сегодня",
    "скоро",
    "теперь",
    "тогда",
    "еще",
    "давай",
    "открой",
    "узнай",
    "вчера",
    "во",
    "когда-нибудь",
    "интересует",
    "лекции",
    "с",
    "для",
    "тут",
}


def component(token):
    return (
        len(token.value) > 1
        and token.value.istitle()
        and token.value.replace("-", "").isalpha()
        and token.key not in NOT_NAMES
        and not token.key.startswith(DATE_WORDS)
    )


def name_span(tokens, start, end):
    selected = [i for i, t in enumerate(tokens) if start <= t.start < end]
    if not selected or not component(tokens[selected[0]]):
        return start, end
    left = right = selected[0]
    while left and component(tokens[left - 1]):
        left -= 1
    while right + 1 < len(tokens) and component(tokens[right + 1]):
        right += 1
    if right - left >= 3:
        return start, end
    if right == left:
        pos = right + 1
        for _ in range(2):
            if pos == len(tokens) or len(tokens[pos].value) != 1 or not tokens[pos].value.isupper():
                return start, end
            pos += 1
            if pos < len(tokens) and tokens[pos].value == ".":
                pos += 1
        right = pos - 1
    elif right < selected[-1]:
        return start, end
    return tokens[left].start, tokens[right].end


def refine(result, tokens):
    if len(result["actions"]) != 1 or result["actions"][0]["intent"] != "teacher":
        return result
    action = result["actions"][0]
    slots = []
    for slot in action["slots"]:
        start, end = slot["start"], slot["end"]
        if slot["name"] == "teacher":
            start, end = name_span(tokens, start, end)
        if slot["name"] == "date":
            span = [t for t in tokens if start <= t.start < end]
            if (
                len(span) == 2
                and span[0].key in ("он", "она", "они", "мы", "я", "там")
                and span[1].key.startswith(DATE_WORDS)
            ):
                start = span[1].start
        if start < action["start"] or end > action["end"] or slots and slots[-1]["end"] > start:
            return result
        slots.append(dict(slot, start=start, end=end))
    return dict(result, actions=[dict(action, slots=slots)])
