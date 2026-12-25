import argparse
import json
import sys
from pathlib import Path

from ai.runtime import Model
from ai.server import parse_request


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", type=Path, required=True)
    model = Model.load(parser.parse_args().model)
    print(json.dumps({"version": model.version}), flush=True)
    for line in sys.stdin.buffer:
        try:
            result = parse_request(model, json.loads(line))
        except (ValueError, RecursionError):
            result = {"error": "invalid request"}
        print(json.dumps(result, allow_nan=False), flush=True)


if __name__ == "__main__":
    main()
