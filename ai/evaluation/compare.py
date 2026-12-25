import argparse
import json
from collections import Counter
from pathlib import Path

from ai.runtime import Model
from ai.schema import WRITE_INTENTS, decode
from ai.training.corpus import DATA, TEST_FILES, annotate, checked_splits, lines, training_lines
from ai.training.metadata import digest


def cases():
    tests = checked_splits(training_lines(), lines("dev.txt"))
    return {name: [(tag, annotate(row)) for tag, row in rows] for name, rows in tests.items()}


def intents(actions):
    return [action["intent"] for action in actions]


def slots(actions):
    return {
        (i, action["intent"], s["name"], s["start"], s["end"])
        for i, action in enumerate(actions)
        for s in action["slots"]
    }


def error_reason(row, name, threshold):
    result = row[name]
    wanted = row["expected"]
    actual = result["actions"]
    if intents(wanted) != intents(actual):
        return "intent"
    if wanted != actual:
        return "span"
    if row.get("question") and result.get("question") != row["question"]:
        return "question"
    if (
        result["confidence"] < threshold
        or row.get("question")
        and result.get("question_confidence", 0) < threshold
    ):
        return "confidence"
    return "correct"


def calibration_metrics(rows, name):
    gaps = [0.0] * 10
    loss = 0.0
    high_errors = 0
    for row in rows:
        result = row[name]
        score = result["confidence"]
        if row.get("question"):
            score = min(score, result.get("question_confidence", 0.0))
        correct = error_reason(row, name, 0.0) == "correct"
        loss += (score - correct) ** 2
        gaps[min(9, int(score * 10))] += score - correct
        high_errors += not correct and score >= 0.9
    return dict(
        brier=loss / len(rows) if rows else None,
        ece=sum(map(abs, gaps)) / len(rows) if rows else None,
        errors_at_90=high_errors,
    )


def measure(rows, name, threshold):
    result = Counter()
    for row in rows:
        wanted = row["expected"]
        predicted = row[name]["actions"]
        confident = row[name]["confidence"] >= threshold
        exact = wanted == predicted
        result["intents"] += intents(wanted) == intents(predicted)
        if row.get("question") and "question" in row[name]:
            specific = row[name]["question"] == row["question"]
            result["questions"] += 1
            result["question_correct"] += specific
            result["joint_correct"] += specific and exact
            result["joint_confident_correct"] += (
                specific and exact and confident and row[name]["question_confidence"] >= threshold
            )
        result["exact"] += exact
        result["confident"] += confident
        result["confident_exact"] += confident and exact
        result["confident_errors"] += confident and not exact
        read_only = WRITE_INTENTS.isdisjoint(intents(wanted))
        false_change = read_only and not WRITE_INTENTS.isdisjoint(intents(predicted))
        result["read_only"] += read_only
        result["false_changes"] += false_change
        result["confident_false_changes"] += confident and false_change
        result["slot_matches"] += len(slots(predicted) & slots(wanted))
        result["slots_expected"] += len(slots(wanted))
        result["slots_predicted"] += len(slots(predicted))
    total = result["slots_predicted"] + result["slots_expected"]
    f1 = round(2 * result["slot_matches"] / total, 4) if total else None
    outcomes = Counter(error_reason(row, name, threshold) for row in rows)
    return {
        **result,
        "slot_f1": f1,
        "outcomes": dict(outcomes),
        "calibration": calibration_metrics(rows, name),
    }


def summary(rows, threshold):
    before = [r["expected"] == r["baseline"]["actions"] for r in rows]
    after = [r["expected"] == r["candidate"]["actions"] for r in rows]
    decisions = [
        (error_reason(row, "baseline", threshold), error_reason(row, "candidate", threshold)) for row in rows
    ]
    return {
        "count": len(rows),
        "strict_corrected": sum(a != "correct" and b == "correct" for a, b in decisions),
        "strict_regressed": sum(a == "correct" and b != "correct" for a, b in decisions),
        "corrected": sum(not a and b for a, b in zip(before, after, strict=True)),
        "regressed": sum(a and not b for a, b in zip(before, after, strict=True)),
        "baseline": measure(rows, "baseline", threshold),
        "candidate": measure(rows, "candidate", threshold),
    }


def unfamiliar_words(case, vocabularies):
    return [
        token.value
        for token, label in zip(case.tokens, case.tags, strict=True)
        if label == "O"
        and token.value.isalpha()
        and all("w:" + token.key not in vocab for vocab in vocabularies)
    ]


def compare(models, examples, threshold):
    vocabularies = [model.vocab for model in models.values()]
    rows = []
    for tag, case in examples:
        expected = decode(case.tokens, case.intents, case.tags)
        row = {
            "tag": tag,
            "context": case.context,
            "text": case.text,
            "expected": expected,
            "unfamiliar_words": unfamiliar_words(case, vocabularies),
        }
        if case.question:
            row["question"] = case.question
        for name, model in models.items():
            parsed = model.parse(case.text, case.context)
            row[name] = {key: parsed[key] for key in ("actions", "confidence")}
            if case.question and "question" in model.params:
                row[name].update(
                    question=parsed.get("question"),
                    question_confidence=parsed.get("question_confidence", 0.0),
                )
        row["outcomes"] = {name: error_reason(row, name, threshold) for name in models}
        rows.append(row)
    by_tag = {
        tag: summary([r for r in rows if r["tag"] == tag], threshold)
        for tag in sorted({r["tag"] for r in rows})
    }
    unfamiliar = [r for r in rows if r["unfamiliar_words"]]
    return {
        "summary": summary(rows, threshold),
        "by_tag": by_tag,
        "with_unfamiliar_words": summary(unfamiliar, threshold),
        "examples": rows,
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--baseline", type=Path, required=True)
    parser.add_argument("--candidate", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--threshold", type=float, default=0.7)
    args = parser.parse_args()
    if not 0 <= args.threshold <= 1:
        parser.error("confidence must be between 0 and 1")
    models = {"baseline": Model.load(args.baseline), "candidate": Model.load(args.candidate)}
    report = {
        "versions": {key: model.version for key, model in models.items()},
        "confidence_threshold": args.threshold,
    }
    for name, samples in cases().items():
        result = compare(models, samples, args.threshold)
        result["hash"] = digest([DATA / TEST_FILES[name]])
        report[name] = result
        print(name, json.dumps(result["summary"], indent=2))
    with args.out.open("x", encoding="utf-8") as file:
        json.dump(report, file, ensure_ascii=False, indent=2)
        file.write("\n")


if __name__ == "__main__":
    main()
