import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

import numpy as np

from ai.model import features, network
from ai.runtime import Model
from ai.training.corpus import annotate
from ai.worker import register_initial_model


class InitialModelTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.registry = Path(temp.name)
        self.source = self.registry / "model.npz"
        vocab = features.vocabulary([annotate("free schedule.day занятия завтра")])
        model = Model(network.initialize(len(vocab), np.random.default_rng(42)), vocab)
        model.save(self.source)
        self.version = model.version
        self.manifest = self.registry / "model.json"
        self.data = {
            "sha256": hashlib.sha256(self.source.read_bytes()).hexdigest(),
            "metrics": dict(
                version=model.version, simple_count=100, combined_count=10, group_count=20,
                critical_count=10, simple=0.95, combined=0.9, top3=0.95, critical=0,
                read_checked=10, read_only=10,
            ),
        }
        self.db = Mock()
        self.db.execute.return_value.fetchone.return_value = None

    def test_initial_release_is_available_for_rollback_without_replacing_history(self):
        register_initial_model(self.db, self.registry)
        self.db.execute.assert_not_called()
        self.manifest.write_text(json.dumps(self.data))
        register_initial_model(self.db, self.registry)
        target = self.registry / (self.version + ".npz")
        self.assertEqual(Model.load(target).version, self.version)
        self.assertEqual(self.db.execute.call_args.args[1][0], self.version)
        self.db.execute.reset_mock()
        self.db.execute.return_value.fetchone.return_value = (1,)
        self.manifest.write_text("invalid")
        register_initial_model(self.db, self.registry)
        self.db.execute.assert_called_once_with("SELECT 1 FROM ai_runs LIMIT 1")

    def test_invalid_initial_release_cannot_be_registered(self):
        for data in (
            {**self.data, "sha256": "0" * 64},
            {**self.data, "metrics": {**self.data["metrics"], "critical": 1}},
            {**self.data, "metrics": {**self.data["metrics"], "version": "0" * 64}},
        ):
            self.manifest.write_text(json.dumps(data))
            with self.assertRaises(ValueError):
                register_initial_model(self.db, self.registry)
        self.assertEqual(list(self.registry.glob("*.npz")), [self.source])
