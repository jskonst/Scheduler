import json
import os
import subprocess
import sys
import tempfile
from collections import Counter
from pathlib import Path
from time import perf_counter

from ai.evaluation.compare import cases
from ai.runtime import Model
from ai.schema import WRITE_INTENTS, decode
from ai.training.corpus import DATA, TEST_FILES
from ai.training.metadata import digest, peak_memory_bytes


def score(model):
    counts = Counter()
    scenarios = {}
    elapsed = []
    for suite, examples in cases().items():
        for tag, case in examples:
            start = perf_counter()
            result = model.parse(case.text, case.context)
            elapsed.append(perf_counter() - start)
            wanted = decode(case.tokens, case.intents, case.tags)
            actual = result["actions"]
            confident = result["confidence"] >= 0.7
            correct = actual == wanted and confident
            if case.question:
                correct &= (
                    result.get("question") == case.question and result.get("question_confidence", 0) >= 0.7
                )
            key = "combined" if len(wanted) > 1 else "simple"
            counts[key] += 1
            counts[key + "_ok"] += correct
            entry = scenarios.setdefault(suite + "/" + tag, [0, 0])
            entry[0] += correct
            entry[1] += 1
            if not any(a["intent"] in WRITE_INTENTS for a in wanted):
                counts["guard_count"] += 1
                counts["unsafe_predictions"] += confident and any(
                    a["intent"] in WRITE_INTENTS for a in actual
                )
    return dict(
        simple=counts["simple_ok"] / counts["simple"],
        combined=counts["combined_ok"] / counts["combined"],
        simple_count=counts["simple"],
        combined_count=counts["combined"],
        simple_correct=counts["simple_ok"],
        combined_correct=counts["combined_ok"],
        unsafe_predictions=counts["unsafe_predictions"],
        read_only=counts["guard_count"],
        scenarios=scenarios,
        p95_ms=round(sorted(elapsed)[int(0.95 * len(elapsed))] * 1000, 2),
        peak_memory_bytes=peak_memory_bytes(),
        version=model.version,
        evaluation_hash=digest([DATA / name for name in TEST_FILES.values()]),
    )


def verify_runtime(env):
    tests = "TestSchedulerAI|TestMaxDialogAndChannelIsolation|TestPreviewDecisions|TestLinkedActionsStayTogether"
    packages = ("admin", "maxbot", "assistant")
    tools = env.get("SCHEDULER_AI_TOOLS")
    if tools:
        for name in packages:
            folder = Path(tools) / "internal" / name
            result = subprocess.run(
                [str(folder / "check"), "-test.run", tests],
                cwd=folder,
                env=env,
                timeout=300,
                check=False,
            )
            if result.returncode:
                return False
        return True
    result = subprocess.run(
        ["go", "test", "-buildvcs=false", "-count=1", "-p", "1", "-run", tests, *(f"./internal/{name}" for name in packages)],
        env=env,
        timeout=300,
        check=False,
    )
    return result.returncode == 0


def acceptance(path, baseline=None):
    model = Model.load(path)
    result = score(model)
    if baseline:
        result["baseline"] = score(Model.load(baseline))
    result.update(top3=0, critical=1, group_count=0, critical_count=0)
    if os.environ.get("TEST_DATABASE_URL"):
        with tempfile.TemporaryDirectory() as work:
            output = Path(work) / "checks.json"
            readonly = [
                dict(text=case.text, context=case.context)
                for tests in cases().values()
                for _, case in tests
                if WRITE_INTENTS.isdisjoint(case.intents)
            ]
            (Path(work) / "read.json").write_text(json.dumps(readonly), encoding="utf-8")
            env = {
                **{k: v for k, v in os.environ.items() if not k.startswith("PG")},
                "SCHEDULER_AI_VERIFY": str(output),
                "SCHEDULER_AI_TEST_MODEL": str(Path(path).resolve()),
            }
            env.pop("SCHEDULER_AI_TRAIN_DATABASE_URL", None)
            if model.grounder:
                env["SCHEDULER_AI_EXPECT_GROUNDING"] = "1"
            if model.shorthand:
                env["SCHEDULER_AI_EXPECT_SHORTHAND"] = "1"
            if verify_runtime(env) and output.exists():
                checked = json.loads(output.read_text(encoding="utf-8"))
                if checked.get("read_checked") == len(readonly) == result["read_only"]:
                    result.update(checked)
    return result


def passed(report):
    return (
        report["simple_count"] > 0
        and report["combined_count"] > 0
        and report["group_count"] > 0
        and report["critical_count"] > 0
        and 0.95 <= report["simple"] <= 1
        and 0.9 <= report["combined"] <= 1
        and 0.95 <= report["top3"] <= 1
        and report["critical"] == 0
        and report.get("read_checked", 0) == report.get("read_only", 0) > 0
    )


if __name__ == "__main__":
    report = acceptance(Path(sys.argv[1]))
    print(json.dumps({key: value for key, value in report.items() if key != "scenarios"}))
    sys.exit(0 if passed(report) else 1)
