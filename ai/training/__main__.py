import argparse
from pathlib import Path

from ai.training.pipeline import run_pipeline


def main():
    parser = argparse.ArgumentParser(description="Train all Scheduler AI components locally")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    args.out.mkdir(parents=True)
    print(run_pipeline(args.out))


if __name__ == "__main__":
    main()
