import argparse
import json
import random
from collections import Counter
from dataclasses import replace
from pathlib import Path

from ai.dialogue import LIMIT
from ai.dialogue.tracking import FIELDS
from ai.runtime import Model
from ai.schema import decode, tokenize
from ai.training.corpus import DIALOGUE_TESTS, annotate, lines
from ai.training.dialogue.history.rollout import held_out
from ai.training.dialogue.ranking.data import Frame, RankedSample, context, contrast, generate


def standard_pairs():
    rows = generate(2021, 240, False, held_out())
    originals = {id(r.example): r for r in rows}
    return [(originals[id(t.example)], t) for t in contrast(rows, 2089)]


def unseen_pairs(seed=937, repetitions=6):
    rng = random.Random(seed)
    pairs = []
    for line in lines(DIALOGUE_TESTS / "reorder.tsv"):
        key, text = line.split("\t")
        selector, target = key.split(":")
        subject = selector == "back"
        expected = "count" if subject else target
        example = annotate("free schedule." + expected + " " + text)
        sources = {f: "back" if f == target else "keep" for f in FIELDS}
        for _ in range(repetitions):
            for attempt in range(100):
                first = Frame("count" if subject else "next", ("2/181", "среда", "алгебра"))
                topics = [target, target] if not subject else ["count", "last"]
                topics.extend(rng.choices(["count", "first", "last", "day", "span"], k=rng.randint(3, 10)))
                frames = [
                    Frame(
                        topic,
                        tuple(
                            v if rng.random() < 0.64 else w
                            for v, w in zip(first.state, ("2/188", "четверг", "физика"), strict=True)
                        ),
                    )
                    for topic in topics
                ]
                samples = []
                for _ in range(2):
                    rng.shuffle(frames)
                    h = context([first, *frames])
                    if subject:
                        positions = [
                            i
                            for i, f in enumerate(frames, 1)
                            if f.state[FIELDS.index(target)] != first.state[FIELDS.index(target)]
                        ]
                    else:
                        positions = [i for i, f in enumerate(frames, 1) if f.topic == target]
                    if not positions:
                        break
                    index = positions[-1] if selector == "earliest" else positions[0]
                    samples.append(
                        RankedSample(h, "carry" if subject else "restore", example, sources, index, selector)
                    )
                if len(samples) == 2 and samples[0].index != samples[1].index:
                    pairs.append(tuple(samples))
                    break
            else:
                raise ValueError("could not create contrasting history")
    return pairs


def matches(branch, row):
    t = branch.predict(row.tokens, row.history)
    hit = t["index"] == row.index
    state = (
        hit
        and t["mode"] == row.mode
        and t["tracking"] == row.sources
        and t["question"] == row.example.question
    )
    slots = decode(row.tokens, row.example.intents, row.example.tags)[0]["slots"]
    return hit, state, state and slots == t["actions"][0]["slots"]


def evaluate(model, pairs):
    branch = model.transitions or model.ranker
    metrics = {}
    for a, b in pairs:
        left, right = matches(branch, a), matches(branch, b)
        for key in ("all", a.selector):
            score = metrics.setdefault(key, Counter())
            score["pairs"] += 1
            for i, field in enumerate(("position", "state", "exact")):
                score[field] += int(left[i] and right[i])
    return metrics


def gold_history(model, suite):
    branch = model.transitions or model.ranker
    counts = {"switch": Counter(), "restore": Counter()}
    previous = None
    frames = []
    for line in lines(DIALOGUE_TESTS / (suite + ".tsv")):
        case, text, group, offset, question, minutes, _, tag, subject = line.split("\t")
        if case != previous:
            frames.clear()
            previous = case
        state = (
            "" if group == "-" else group,
            "сегодня" if offset == "0" else offset,
            "" if subject == "-" else subject,
        )
        want = Frame(question, state), int(minutes)
        if frames and tag in counts:
            history = context([f for f, _ in frames])
            predicted = branch.predict(tokenize(text), replace(history, duration=frames[0][1] > 0))
            mode = predicted["mode"]
            guess = "switch" if mode in ("request", "switch") else "restore" if mode == "restore" else "other"
            counts[tag]["total"] += 1
            counts[tag][guess] += 1
            if tag == "restore":
                index = predicted["index"]
                counts[tag]["found"] += int(guess == tag and index is not None and frames[index] == want)
        frames.insert(0, want)
        del frames[LIMIT:]
    return counts


def main():
    parser = argparse.ArgumentParser()
    for arg in ("baseline", "candidate", "out"):
        parser.add_argument("--" + arg, type=Path, required=True)
    args = parser.parse_args()
    models = {k: Model.load(getattr(args, k)) for k in ("baseline", "candidate")}
    report = {"versions": {k: m.version for k, m in models.items()}}
    for name, pairs in (("standard", standard_pairs()), ("unseen", unseen_pairs())):
        report[name] = {k: evaluate(model, pairs) for k, model in models.items()}
        print(name, {k: v["all"] for k, v in report[name].items()})
    report["gold_history"] = {
        s: {k: gold_history(m, s) for k, m in models.items()} for s in ("field21", "field21b")
    }
    with args.out.open("x", encoding="utf-8") as file:
        json.dump(report, file, indent=2)
        file.write("\n")


if __name__ == "__main__":
    main()
