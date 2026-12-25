import re
from dataclasses import dataclass

INTENTS = (
    "unknown",
    "schedule",
    "register",
    "change_group",
    "daily_on",
    "daily_off",
    "lesson_room",
    "note",
    "export",
    "reminder",
    "teacher",
    "next_lesson",
)
WRITE_INTENTS = frozenset(
    {"register", "change_group", "daily_on", "daily_off", "note", "lesson_room", "reminder"}
)
QUESTIONS = ("day", "first", "last", "span", "count", "gaps", "lunch", "current", "next")
SLOTS = (
    "group",
    "university",
    "teacher",
    "role",
    "date",
    "time",
    "subject",
    "room",
    "note",
    "format",
    "minutes",
    "scope",
)
TAGS = ("O",) + tuple(f"{prefix}-{name}" for name in SLOTS for prefix in ("B", "I"))
CONTEXTS = ("free", "setup", "lesson")
MAX_TOKENS = 96
MAX_CHARS = 1024
TOKEN = re.compile(r"\d{1,2}:\d\d|\w+(?:[-–—/\\]\w+)+|\w+|[^\w\s]")


@dataclass(frozen=True)
class Token:
    value: str
    start: int
    end: int

    @property
    def key(self):
        return re.sub(r"\d", "0", self.value.lower().replace("ё", "е"))


def tokenize(text):
    if not isinstance(text, str) or not text.strip() or len(text) > MAX_CHARS:
        raise ValueError("invalid text")
    text.encode("utf-8")
    tokens = [Token(m.group(), m.start(), m.end()) for m in TOKEN.finditer(text)]
    if not 0 < len(tokens) <= MAX_TOKENS:
        raise ValueError("invalid token count")
    return tokens


def decode(tokens, intents, tags):
    actions = []
    previous_tag = ""
    for token, intent, tag in zip(tokens, intents, tags, strict=True):
        if not actions or actions[-1]["intent"] != intent:
            actions.append({"intent": intent, "start": token.start, "end": token.end, "slots": []})
            previous_tag = ""
        action = actions[-1]
        action["end"] = token.end
        slots = action["slots"]
        if tag != "O":
            prefix, name = tag.split("-", 1)
            if prefix == "I" and previous_tag == name:
                slots[-1]["end"] = token.end
            else:
                slots.append({"name": name, "start": token.start, "end": token.end})
            previous_tag = name
        else:
            previous_tag = ""
    return actions
