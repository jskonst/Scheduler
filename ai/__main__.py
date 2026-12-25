import argparse
import json
from pathlib import Path

from ai.runtime import Model
from ai.schema import CONTEXTS


def describe(model, text, context):
    result = model.parse(text, context)
    for action in result["actions"]:
        action["text"] = text[action["start"] : action["end"]]
        for slot in action["slots"]:
            slot["value"] = text[slot["start"] : slot["end"]]
    return json.dumps(result, indent=2, ensure_ascii=False)


def main():
    parser = argparse.ArgumentParser(
        description="Проверка разбора текста Scheduler AI без подключения к ботам"
    )
    parser.add_argument("--model", type=Path, required=True)
    parser.add_argument("--context", choices=CONTEXTS, default="free")
    parser.add_argument("text", nargs="?")
    args = parser.parse_args()
    model = Model.load(args.model)
    if args.text is not None:
        try:
            print(describe(model, args.text, args.context))
        except ValueError as error:
            parser.error(str(error))
        return
    while True:
        try:
            text = input("Scheduler AI › ")
            if not text.strip():
                return
            print(describe(model, text, args.context))
        except (EOFError, KeyboardInterrupt):
            return
        except ValueError as error:
            print(error)


if __name__ == "__main__":
    main()
