import json
import os
import tempfile
import unittest
from importlib import import_module
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np

from ai.model.estimation import PRIOR, Estimator
from ai.training import corpus, pipeline
from ai.training.calibration import optimize


class PipelineTest(unittest.TestCase):
    def test_pipeline_chains_models_and_limits_reviewed_data(self):
        examples = [["schedule", "мои занятия"]]
        components = SimpleNamespace(
            shorthand=True, reader=True, resumer=True, anchor=True, implicit=True, estimator=True
        )
        sensitive = {
            "SCHEDULER_AI_TRAIN_DATABASE_URL": "dsn",
            "BOT_TOKEN": "key",
            "PGPASSWORD": "secret",
            "SCHEDULER_AI_REVIEWED": "old",
            "SCHEDULER_AI_TOOLS": "/app",
        }
        previous = None
        reviewed = []

        def run(command, *, env, input, check, timeout):
            nonlocal previous
            self.assertTrue(check)
            self.assertTrue(callable(import_module(command[2]).main))
            self.assertFalse({"SCHEDULER_AI_TRAIN_DATABASE_URL", "BOT_TOKEN", "PGPASSWORD"} & env.keys())
            stage = command[2].split(".")[-2]
            if stage in ("catalog", "shorthand", "grounding", "replay"):
                expected = "ai-replay" if stage == "replay" else "ai-catalog"
                self.assertEqual(Path(command[command.index("--bridge") + 1]), Path("/app") / expected)
            else:
                self.assertNotIn("--bridge", command)
            if input is not None:
                reviewed.append(command[2])
                self.assertEqual(env["SCHEDULER_AI_REVIEWED"], "stdin")
                self.assertEqual(json.loads(input), examples)
            else:
                self.assertNotIn("SCHEDULER_AI_REVIEWED", env)
            if previous is None:
                self.assertNotIn("--base", command)
            else:
                self.assertEqual(command[command.index("--base") + 1], str(previous))
            target = Path(command[command.index("--out") + 1])
            if target.suffix == ".npz":
                target.touch()
                return
            if "--data" in command:
                self.assertTrue(Path(command[command.index("--data") + 1]).is_file())
            target.mkdir()
            previous = target / "model.npz"
            previous.touch()

        with tempfile.TemporaryDirectory() as work, patch.dict(os.environ, sensitive), patch.object(
            pipeline.subprocess, "run", side_effect=run
        ), patch.object(pipeline.Model, "load", return_value=components) as load:
            result = pipeline.run_pipeline(Path(work), examples)
            self.assertEqual(result, Path(work) / "complete" / "model.npz")
            load.assert_called_once_with(result)
            self.assertEqual(reviewed, ["ai.train", "ai.training.complete"])

    def test_incomplete_candidate_fails_before_acceptance(self):
        with tempfile.TemporaryDirectory() as work, patch.object(
            pipeline, "stages", return_value=[pipeline.Stage("core", "ai.train")]
        ), patch.object(pipeline.subprocess, "run"), patch.object(
            pipeline.Model,
            "load",
            return_value=SimpleNamespace(
                shorthand=True, reader=True, resumer=True, anchor=True, implicit=True, estimator=None
            ),
        ):
            root = Path(work)
            with self.assertRaises(FileNotFoundError):
                pipeline.run_pipeline(root)
            (root / "core").mkdir()
            (root / "core" / "model.npz").touch()
            with self.assertRaisesRegex(ValueError, "incomplete"):
                pipeline.run_pipeline(root)

    def test_reviewed_examples_respect_holdouts_and_duplicates(self):
        with patch.object(
            corpus, "training_lines", return_value=["free schedule пары сегодня"]
        ), patch.object(corpus, "lines", return_value=["free schedule пары завтра"]), patch.object(
            corpus, "evaluation_sets", return_value={"test": [("new", "free schedule пары вчера")]}
        ), patch.object(
            corpus, "held_dialogues", return_value={"пары в среду"}
        ):
            examples = [
                ("schedule", text)
                for text in (
                    "Пары сегодня",
                    "пары завтра!",
                    "пары вчера",
                    "пары в среду",
                    "занятия",
                    "Занятия?",
                )
            ]
            train, dev = corpus.dataset(variants=1, reviewed=examples)
            self.assertEqual([row.text for row in train], ["пары сегодня", "занятия"])
            self.assertEqual([row.text for row in dev], ["пары завтра"])

    def test_feedback_filter_covers_dialogue_and_probe_files(self):
        held = corpus.held_dialogues(include_probes=True)
        blind = corpus.lines(corpus.DIALOGUE_TESTS / "blind.tsv")[0].split("\t")[1]
        probe = corpus.lines(corpus.DIALOGUE_TESTS / "implicit_probe.txt")[0]
        self.assertIn(corpus.normalized(blind), held)
        self.assertIn(corpus.normalized(corpus.annotate(probe).text), held)

    def test_calibration_handles_conflicting_high_confidence_examples(self):
        features = np.ones((250, len(PRIOR)))
        features[:, 1:3] = 6.9
        labels = np.arange(len(features)) % 2
        with np.errstate(over="raise", invalid="raise"):
            estimator = Estimator(optimize(features, labels))
        self.assertLess(abs(float(features[0] @ estimator.weights)), 0.1)
