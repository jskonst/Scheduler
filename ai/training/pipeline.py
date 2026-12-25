import json
import os
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

from ai.runtime import Model


@dataclass(frozen=True)
class Stage:
    name: str
    module: str
    args: tuple[str, ...] = ()
    reviewed: bool = False
    produces_model: bool = True


def stages(root: Path):
    confidence_data = str(root / "confidence.npz")
    yield Stage("core", "ai.train", reviewed=True)
    yield Stage("short", "ai.training.dialogue.history.train", ("--chains", "9000"))
    yield Stage("long", "ai.training.dialogue.history.train", ("--long", "--chains", "9600"))
    yield Stage(
        "recovery", "ai.training.dialogue.history.retrain", ("--chains", "2400", "--rehearsal", "1600")
    )
    yield Stage("doubts", "ai.training.dialogue.doubts.train", ("--size", "60000"))
    yield Stage(
        "confidence_data",
        "ai.training.dialogue.confidence.collect",
        ("--out", confidence_data, "--size", "36000", "--holdout", "2400"),
        produces_model=False,
    )
    yield Stage("confidence", "ai.training.dialogue.confidence.train", ("--data", confidence_data))
    for name in (
        "focus",
        "trajectory",
        "tracking",
        "ranking",
        "transition",
        "selective",
        "isolation",
        "review",
        "origin",
        "audit",
        "replay",
        "subjects",
    ):
        yield Stage(name, f"ai.training.dialogue.{name}.train")
    yield Stage("catalog", "ai.training.catalog.train")
    for name in ("opening", "switching", "planning", "grounding", "shorthand"):
        yield Stage(name, f"ai.training.dialogue.{name}.train")
    yield Stage("complete", "ai.training.complete", reviewed=True)


def training_environment():
    env = {**os.environ, "OPENBLAS_NUM_THREADS": "1", "OMP_NUM_THREADS": "1", "PYTHONUTF8": "1"}
    for key in list(env):
        if (
            key == "SCHEDULER_AI_REVIEWED"
            or key.startswith("PG")
            or any(word in key.upper() for word in ("SECRET", "TOKEN", "PASSWORD", "DATABASE", "ACCESS_KEY"))
        ):
            del env[key]
    return env


def run_pipeline(root: Path, examples=()) -> Path:
    env = training_environment()
    data = json.dumps(examples).encode() if examples else None
    previous = None
    for stage in stages(root):
        command = [sys.executable, "-m", stage.module, *stage.args]
        tools = os.environ.get("SCHEDULER_AI_TOOLS")
        if tools and stage.name in {"catalog", "grounding", "shorthand", "replay"}:
            binary = "ai-replay" if stage.name == "replay" else "ai-catalog"
            command.extend(("--bridge", str(Path(tools) / binary)))
        if previous is not None:
            command.extend(("--base", str(previous)))
        folder = root / stage.name
        if stage.produces_model:
            command.extend(("--out", str(folder)))
        payload = data if stage.reviewed else None
        settings = env if payload is None else {**env, "SCHEDULER_AI_REVIEWED": "stdin"}
        print(f"Training stage: {stage.name}", flush=True)
        subprocess.run(command, env=settings, check=True, input=payload, timeout=86400)
        if stage.produces_model:
            previous = folder / "model.npz"
            if not previous.is_file():
                raise FileNotFoundError(previous)

    model = Model.load(previous)
    if not all((model.shorthand, model.reader, model.resumer, model.anchor, model.implicit, model.estimator)):
        raise ValueError("incomplete dialogue model")
    return previous
