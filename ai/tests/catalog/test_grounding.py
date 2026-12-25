import tempfile
import unittest
from pathlib import Path

import numpy as np

from ai.dialogue.grounding import EVIDENCE, Grounder, matrix
from ai.dialogue.planning import Planner
from ai.model import features, network
from ai.model.catalog import SHAPES, WIDTH, Ranker
from ai.runtime import Model
from ai.server import parse_request
from ai.training.corpus import annotate, normalized
from ai.training.dialogue.grounding.data import dataset
from ai.training.dialogue.planning.train import fit


class GroundingTest(unittest.TestCase):
    def setUp(self):
        self.rows = [[0.0] * WIDTH, [0.0] * WIDTH]
        self.evidence = [[0.0] * EVIDENCE, [0.0] * EVIDENCE]
        self.evidence[0][WIDTH] = 1.0
        self.evidence[1][WIDTH] = 0.0
        vocab = features.vocabulary([annotate("free schedule.day занятия по {subject:геодезии}")])
        params = network.initialize(len(vocab), np.random.default_rng(42), questions=True)
        catalog = Ranker({k: np.zeros(shape, np.float32) for k, shape in SHAPES.items()})
        planner = Planner({k: np.zeros(shape, np.float32) for k, shape in Planner.shapes.items()})
        self.base = dict(params=params, vocab=vocab, catalog=catalog, planner=planner)

    def test_schedule_changes_the_decision(self):
        paired = [
            (matrix(self.rows, self.evidence), 0),
            (matrix(self.rows, self.evidence[::-1]), 1),
            (matrix(self.rows, [self.evidence[1]] * 2), 2),
        ]
        model, _ = fit(paired * 50, paired, 32, 6, Grounder)
        for x, label in paired:
            self.assertEqual(model.forward(x)[1].argmax(), label)
        version = Model(**self.base, grounder=model)
        for order, label in ((self.evidence, 0), (self.evidence[::-1], 1)):
            scores = parse_request(version, dict(catalog=self.rows, evidence=order))
            self.assertEqual(len(scores["plans"]), 3)
            self.assertAlmostEqual(sum(scores["plans"]), 1.0, places=6)
            self.assertEqual(np.argmax(scores["plans"]), label)

    def test_legacy_and_invalid_evidence(self):
        legacy = Model(**self.base)
        expected = parse_request(legacy, dict(catalog=self.rows))
        self.assertNotIn("plans", expected)
        self.assertEqual(expected, parse_request(legacy, dict(catalog=self.rows, evidence=self.evidence)))
        for invalid in (
            [],
            None,
            self.evidence[:1],
            [[0.0]] * 2,
            [[True] * EVIDENCE] * 2,
            [[1.1] * EVIDENCE] * 2,
            [[float("nan")] * EVIDENCE] * 2,
        ):
            with self.assertRaises(ValueError):
                parse_request(legacy, dict(catalog=self.rows, evidence=invalid))

    def test_dataset_isolation(self):
        dev = {normalized(row.text) for row in dataset(3202, 20, True)}
        train = dataset(3201, 50, exclude=dev)
        self.assertTrue(dev.isdisjoint(normalized(row.text) for row in train))
        pairs = {row.text: row for row in train if row.kind == "in_schedule"}
        self.assertGreater(len(pairs), 20)
        for row in train:
            if row.kind == "not_scheduled":
                self.assertIn(pairs[row.text].target, pairs[row.text].scheduled)
                self.assertNotIn(pairs[row.text].target, row.scheduled)
                self.assertEqual(pairs[row.text].hint, row.hint)
                self.assertFalse(row.target)

    def test_roundtrip(self):
        params = {name: np.zeros(shape, dtype=np.float32) for name, shape in Grounder.shapes.items()}
        for invalid in (
            dict(params, bias=np.zeros(1)),
            dict(params, extra=params["bias"]),
            dict(params, score=params["score"] + np.nan),
        ):
            with self.assertRaises(ValueError):
                Grounder(invalid)
        model = Model(**self.base, grounder=Grounder(params))
        self.assertNotEqual(model.version, Model(**self.base).version)
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "model.npz"
            model.save(path)
            restored = Model.load(path)
            self.assertEqual(restored.version, model.version)
            self.assertNotIn("plans", parse_request(restored, dict(catalog=self.rows)))
            with np.load(path) as arrays:
                data = dict(arrays)
            data["grounder.input"][1, 0] += 1
            np.savez(path, **data)
            with self.assertRaises(ValueError):
                Model.load(path)
