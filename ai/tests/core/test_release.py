import json
import socket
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
    @unittest.skipUnless(hasattr(socket, "AF_UNIX"), "Unix socket transport")
    def test_model_socket_health_and_restart(self):
        vocab = features.vocabulary([annotate("free schedule.day занятия завтра")])
        model = Model(network.initialize(len(vocab), np.random.default_rng(42)), vocab)
        with tempfile.TemporaryDirectory() as work:
            path = Path(work) / "model.sock"
            for _ in range(2):
                with Server(model, 0, socket_path=path) as server, socket.socket(socket.AF_UNIX) as client:
                    self.assertEqual(path.stat().st_mode & 0o777, 0o660)
                    client.settimeout(3)
                    client.connect(str(path))
                    client.sendall(b"GET /healthz HTTP/1.0\r\n\r\n")
                    server.handle_request()
                    with client.makefile("rb") as stream:
                        headers, body = stream.read().split(b"\r\n\r\n", 1)
                    self.assertIn(b"200 OK", headers)
                    self.assertEqual(json.loads(body), {"version": model.version})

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
