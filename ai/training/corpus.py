import json
import random
import re
from dataclasses import dataclass, replace
from pathlib import Path

from ai.schema import CONTEXTS, INTENTS, QUESTIONS, SLOTS, Token, tokenize

DATA = Path(__file__).resolve().parents[1] / "data"
DIALOGUE_DATA = DATA / "dialogue"
DIALOGUE_TESTS = DATA / "evaluation" / "dialogue"
GREETINGS = (
    "привет,",
    "слушай,",
    "здравствуйте!",
    "бот,",
    "добрый день,",
    "эй,",
    "Привет!",
    "а",
    "кстати,",
    "так,",
    "и ещё,",
    "ну",
    "извините,",
    "ок,",
    "подожди,",
    "доброе утро!",
    "пожалуйста,",
    "привет 👋",
    "🙂",
    "Scheduler,",
)
SLOT = re.compile(r"\{([a-z_]+)(?:\.([a-z_]+))?(?::([^{}]+))?\}")


@dataclass(frozen=True)
class Example:
    text: str
    context: str
    tokens: list[Token]
    intents: list[str]
    tags: list[str]
    question: str = ""


def annotate(line, values=None):
    context, clauses = line.split(" ", 1)
    if context not in CONTEXTS:
        raise ValueError(context)
    text = ""
    tokens, intents, tags = [], [], []
    question = ""
    for clause in clauses.split(" | "):
        intent, template = clause.split(" ", 1)
        intent, sep, subtype = intent.partition(".")
        if sep:
            if (
                " | " in clauses
                or subtype not in QUESTIONS
                or intent not in ("schedule", "next_lesson")
                or (intent == "next_lesson") != (subtype in ("current", "next"))
            ):
                raise ValueError(clause)
            question = subtype
        if intent not in INTENTS:
            raise ValueError(intent)
        if text:
            text += " "
        start = len(text)
        spans = []
        last = 0
        for match in SLOT.finditer(template):
            name, form, literal = match.groups()
            if name not in SLOTS or (form and literal):
                raise ValueError(name)
            text += template[last : match.start()]
            key = f"{name}.{form}" if form else name
            value = literal or (values or {}).get(key)
            if not value:
                raise ValueError(f"missing value for {key} in {line}")
            spans.append((len(text), len(text) + len(value), name))
            text += value
            last = match.end()
        text += template[last:]
        if "{" in text or "}" in text:
            raise ValueError(template)
        for t in tokenize(text[start:]):
            token = Token(t.value, t.start + start, t.end + start)
            tokens.append(token)
            intents.append(intent)
            tag = "O"
            for left, right, name in spans:
                if left <= token.start < right:
                    tag = ("B-" if token.start == left else "I-") + name
            tags.append(tag)
        for left, right, _ in spans:
            if not any(t.start == left for t in tokens) or not any(t.end == right for t in tokens):
                raise ValueError(template)
    if tokenize(text) != tokens:
        raise ValueError(line)
    return Example(text, context, tokens, intents, tags, question)


def lines(name):
    return [s.strip() for s in (DATA / name).read_text(encoding="utf-8").splitlines() if s.strip()]


def bank(name):
    result = {}
    for line in lines(DIALOGUE_DATA / (name + ".txt")):
        key, texts = line.split(" ", 1)
        result[key] = texts.split("|")
    return result


def training_files():
    root = DATA / "train"
    manifest = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
    files = [root / name for name in manifest]
    if len(files) != len(set(files)) or set(files) != set(root.rglob("*.txt")):
        raise ValueError("training manifest does not match the template files")
    return files


def training_lines():
    return [line for path in training_files() for line in lines(path)]


def family(line):
    _, clauses = line.split(" ", 1)
    text = " ".join(clause.split(" ", 1)[1] for clause in clauses.split(" | "))
    return normalized(SLOT.sub(r"{\1}", text))


def normalized(text):
    return " ".join(re.findall(r"[\w{}]+", text.casefold().replace("ё", "е")))


TEST_FILES = {
    "unseen": "evaluation/unseen.tsv",
    "diagnostic": "evaluation/diagnostic.txt",
    "fresh": "evaluation/fresh.tsv",
    "challenge": "evaluation/challenge.tsv",
    "blind": "evaluation/blind.tsv",
    "questions": "evaluation/questions.tsv",
    "recheck": "evaluation/recheck.tsv",
    "field16": "evaluation/field16.tsv",
}


def evaluation_sets():
    return {
        name: [
            tuple(row.split("\t", 1)) if filename.endswith(".tsv") else ("original", row)
            for row in lines(filename)
        ]
        for name, filename in TEST_FILES.items()
    }


def held_dialogues(*, include_probes=False):
    folder = DIALOGUE_TESTS
    files = (
        folder.glob("*.tsv")
        if include_probes
        else (*folder.glob("field*.tsv"), folder / "mistakes.tsv", folder / "reorder.tsv")
    )
    held = {normalized(line.split("\t")[1]) for path in files for line in lines(path)}
    if include_probes:
        held.update(
            normalized(annotate(line).text) for path in folder.glob("*_probe.txt") for line in lines(path)
        )
        held.update(normalized(line.split(" | ", 1)[1]) for line in lines(folder / "planning_blind.txt"))
    return held


def checked_splits(train, dev):
    tests = evaluation_sets()
    splits = {"train": train, "dev": dev, **{name: [row for _, row in rows] for name, rows in tests.items()}}
    check_splits(splits)
    return tests


def check_splits(splits):
    owners = {}
    for split, rows in splits.items():
        for line in rows:
            key = family(line)
            owner = owners.setdefault(key, split)
            if owner != split:
                raise ValueError(f"overlapping {owner} and {split} templates: {line}")


def augment(example, rng, index):
    if index == 0:
        return example
    text = example.text
    if index % 4 == 2:
        candidates = [
            t
            for t, tag in zip(example.tokens, example.tags, strict=True)
            if tag in ("O", "B-role", "B-university", "B-subject", "B-date")
            and t.value.isalpha()
            and len(t.value) >= 5
        ]
        if candidates:
            token = rng.choice(candidates)
            pos = rng.randrange(token.start + 1, token.end - 1)
            pair = text[pos : pos + 2]
            typo = rng.choice([pair[::-1], pair[::-1], pair[1:], pair[0] + pair])
            text = text[:pos] + typo + text[pos + 2 :]
    if index % 4 == 1:
        text = text[:1].upper() + text[1:]
    elif index % 4 == 3:
        text = text.lower()
    tokens = tokenize(text)
    if len(tokens) != len(example.tokens):
        raise ValueError(f"augmentation changed token boundaries: {text}")
    if len(tokens) > 2 and (index == 8 or (index in (4, 6, 10) and all(t == "O" for t in example.tags))):
        greeting = rng.choice(GREETINGS)
        count = len(tokenize(greeting))
        text = greeting + " " + text
        return replace(
            example,
            text=text,
            tokens=tokenize(text),
            intents=[example.intents[0]] * count + example.intents,
            tags=["O"] * count + example.tags,
        )
    return replace(example, text=text, tokens=tokens)


def dataset(seed=42, variants=12, *, reviewed=()):
    rng = random.Random(seed)
    values = json.loads((DATA / "values.json").read_text(encoding="utf-8"))
    train, dev = training_lines(), lines("dev.txt")
    if not train or not dev or variants < 1:
        raise ValueError("empty dataset")
    tests = checked_splits(train, dev)
    reserved = {normalized(annotate(row).text) for row in dev}
    reserved.update(normalized(annotate(row).text) for rows in tests.values() for _, row in rows)
    reserved.update(held_dialogues())
    examples = {}
    for line in train:
        for i in range(variants):
            example = annotate(line, {k: rng.choice(v) for k, v in values.items()})
            example = augment(example, rng, i)
            if normalized(example.text) in reserved:
                if i or any(not literal for _, _, literal in SLOT.findall(line)):
                    continue
                raise ValueError(f"held-out example in training: {example.text}")
            key = (example.context, example.text)
            if key in examples and examples[key] != example:
                raise ValueError(f"ambiguous annotation {key}")
            examples[key] = example
    if reviewed:
        seen = reserved | held_dialogues(include_probes=True)
        seen.update(normalized(row.text) for row in examples.values())
        for label, phrase in reviewed:
            key = normalized(phrase)
            if key in seen:
                continue
            example = annotate(f"free {label} {phrase}")
            if example.text == phrase:
                seen.add(key)
                examples[(example.context, phrase)] = example
    validation = [annotate(line) for line in dev]
    return list(examples.values()), validation
