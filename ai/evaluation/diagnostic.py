import argparse
import json
from pathlib import Path

from ai.runtime import Model
from ai.schema import decode
from ai.training.core import evaluate
from ai.training.corpus import TEST_FILES, annotate, family, lines, training_lines


def examples():
    known = set(map(family, training_lines() + lines("dev.txt")))
    rows = lines(TEST_FILES["diagnostic"])
    if any(family(row) in known for row in rows):
        raise ValueError("diagnostic template in training or development set")
    return [annotate(row) for row in rows]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", type=Path, required=True)
    args = parser.parse_args()
    model = Model.load(args.model)
    cases = examples()
    result = {"version": model.version, "metrics": evaluate(model, cases), "examples": []}
    for item in cases:
        parsed = model.parse(item.text, item.context)
        result["examples"].append(
            {
                "text": item.text,
                "context": item.context,
                "expected": decode(item.tokens, item.intents, item.tags),
                "actual": parsed["actions"],
                "confidence": parsed["confidence"],
            }
        )
    print(json.dumps(result, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
