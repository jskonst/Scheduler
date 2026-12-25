import tempfile
import unittest
from pathlib import Path

import numpy as np

from ai.model import features, network
from ai.model.catalog import SHAPES, WIDTH, Ranker
from ai.runtime import Model
from ai.server import parse_request
from ai.training.catalog.data import cases
from ai.training.catalog.train import train
from ai.training.corpus import annotate


class CatalogTest(unittest.TestCase):
    def test_isolated_and_reproducible(self):
        def sample(seed, validation):
            return {row["text"] for row, *_ in cases(seed, validation)}

        train_text = sample(28017, False)
        self.assertGreater(len(train_text), 2500)
        self.assertTrue(train_text.isdisjoint(sample(28018, True)))

    def test_training_and_reload(self):
        rng = np.random.default_rng(42)
        x = np.repeat(np.eye(WIDTH, dtype=np.float32)[:3], 90, axis=0)
        labels = np.repeat(np.arange(3), 90)
        ranker = train(x, labels, 73, 24)
        np.testing.assert_array_equal(ranker.scores(x).argmax(axis=1), labels)
        vocab = features.vocabulary([annotate("free schedule расписание {group:4/148}")])
        params = network.initialize(len(vocab), rng)
        old, model = Model(params, vocab), Model(params, vocab, catalog=ranker)
        self.assertNotEqual(old.version, model.version)
        req = {"catalog": x[:3].tolist()}
        self.assertEqual(parse_request(old, req)["scores"], [])
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "model.npz"
            model.save(path)
            result = parse_request(Model.load(path), req)
            self.assertEqual(result["version"], model.version)
            np.testing.assert_allclose(result["scores"], ranker.scores(x[:3]))
            with np.load(path) as arrays:
                data = dict(arrays)
            data["catalog.hidden"][2] += 1
            np.savez(path, **data)
            with self.assertRaises(ValueError):
                Model.load(path)

    def test_protocol(self):
        model = Model({}, {})
        for bad in (
            [],
            [0.0],
            [[0.0] * (WIDTH - 1)],
            [[0.0] * WIDTH] * 33,
            [[float("nan")] * WIDTH],
            [[True] * WIDTH],
            [[-1.0] * WIDTH],
            [[2] * WIDTH],
        ):
            with self.assertRaises(ValueError):
                parse_request(model, {"catalog": bad})
        with self.assertRaises(ValueError):
            parse_request(model, {"text": "физика", "catalog": [[1] * WIDTH]})
        params = {name: np.zeros(shape, np.float32) for name, shape in SHAPES.items()}
        params["bias"][0] = np.inf
        with self.assertRaises(ValueError):
            Ranker(params)
