import tempfile
import unittest
from pathlib import Path

import numpy as np

from ai.model import features, network
from ai.release import passed
from ai.runtime import Model
from ai.server import Server
from ai.training.corpus import annotate


class ReleaseTest(unittest.TestCase):
    def test_incomplete_or_failed_checks_block_release(self):
        report = dict(
            simple_count=100,
            combined_count=10,
            group_count=20,
            critical_count=10,
            simple=0.95,
            combined=0.9,
            top3=0.95,
            critical=0,
            read_checked=10,
            read_only=10,
        )
        self.assertTrue(passed(report))
        for key, value in dict(
            simple=0.9499,
            combined=0.899,
            top3=0.94,
            critical=1,
            read_checked=9,
            simple_count=0,
            group_count=0,
            critical_count=0,
            combined_count=0,
        ).items():
            self.assertFalse(passed({**report, key: value}), key)

    def test_candidate_does_not_replace_active_and_corrupt_version_is_ignored(self):
        vocab = features.vocabulary([annotate("free schedule.day занятия завтра")])
        first, second = [
            Model(network.initialize(len(vocab), np.random.default_rng(seed)), vocab) for seed in range(2)
        ]
        with tempfile.TemporaryDirectory() as work:
            folder = Path(work)
            marker = folder / "active"
            for model in (first, second):
                model.save(folder / (model.version + ".npz"))
            with Server(first, 0, folder) as server:
                self.assertEqual(second.version, server.current(second.version).version)
                self.assertEqual(first.version, server.current().version)
                marker.write_text(second.version, encoding="ascii")
                self.assertEqual(second.version, server.current().version)
                marker.write_text("a" * 64, encoding="ascii")
                (folder / ("a" * 64 + ".npz")).write_bytes(b"truncated")
                self.assertEqual(second.version, server.current().version)
                marker.write_text(first.version, encoding="ascii")
                self.assertEqual(first.version, server.current().version)
