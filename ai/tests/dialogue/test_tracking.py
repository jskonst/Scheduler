import json
import unittest
from unittest.mock import Mock

import numpy as np

from ai.dialogue import History, tracking
from ai.model import network
from ai.model.checkpoint import read_weights
from ai.schema import tokenize
from ai.server import parse_request
from ai.training.corpus import normalized
from ai.training.dialogue.history.rollout import held_out
from ai.training.dialogue.tracking.data import build
from ai.training.dialogue.tracking.train import batches, encode


class TrackingTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.train, cls.dev = build(242, 64, 20)
        vocab = tracking.terms(cls.train)
        cls.tracker = tracking.Tracker(tracking.initialize(len(vocab), np.random.default_rng(42)), vocab)

    def test_isolated_dialogues(self):
        texts = {normalized(row.example.text) for row in self.train}
        self.assertTrue(texts.isdisjoint(held_out()))
        self.assertTrue(texts.isdisjoint(normalized(row.example.text) for row in self.dev))
        self.assertEqual(len(self.train), 64 * 23 // 2)
        for key in tracking.FIELDS:
            self.assertEqual({row.sources[key] for row in self.train}, set(tracking.SOURCES))
        for row in self.train:
            if row.mode != "pass":
                for key in tracking.FIELDS:
                    self.assertEqual(row.sources[key] == "set", "B-" + key in row.example.tags)

    def test_independent_gradients(self):
        batch = encode(self.tracker, self.train[:20])
        inputs, labels = next(batches(batch))
        params = self.tracker.params
        grad = network.gradients(params, inputs, labels, None)

        def loss():
            predictions, _ = network.forward(params, inputs)
            total = 0
            for pred, target in zip(predictions[2:], labels[2:], strict=True):
                keep = target >= 0
                total -= np.log(pred[keep, target[keep]]).sum() / len(target)
            return total

        for key in ("question", "track_group", "track_date", "track_subject"):
            i = np.unravel_index(abs(grad[key]).argmax(), grad[key].shape)
            old = params[key][i]
            params[key][i] = old + 0.01
            plus = loss()
            params[key][i] = old - 0.01
            minus = loss()
            params[key][i] = old
            self.assertGreater(abs(grad[key][i]), 0.0001)
            self.assertAlmostEqual(float(grad[key][i]), float((plus - minus) / 0.02), delta=0.0002)

    def test_model_contract(self):
        data = {"tracker." + key: v for key, v in self.tracker.params.items()}
        data["tracker.vocab"] = json.dumps(self.tracker.vocab)
        restored = tracking.Tracker(*read_weights(data, "tracker."))
        row = self.dev[0]
        self.assertEqual(
            restored.predict(row.tokens, row.history), self.tracker.predict(row.tokens, row.history)
        )
        data["tracker.track_group"] = data["tracker.track_group"][:, :-1]
        with self.assertRaises(ValueError):
            read_weights(data, "tracker.")
        for flag in tracking.FLAGS:
            with self.assertRaises(ValueError):
                parse_request(None, {"text": "а завтра", "history": {"last": "day", flag: 1}})

    def test_preserve_other_routes(self):
        tracker = Mock()
        history = History("count", group_active=True, subject_active=True)
        for intent, text in (
            ("schedule", "отмени занятие по математике"),
            ("unknown", "реши задачу по физике"),
            ("note", "запиши домашку"),
            ("teacher", "покажи пары Петрова"),
        ):
            prior = {"actions": [{"intent": intent, "slots": []}]}
            self.assertIs(tracking.resolve(prior, tracker, tokenize(text), history), prior)
        tracker.predict.assert_not_called()

    def test_new_subject_needs_evidence(self):
        for text, expected in (
            ("на завтра зоологию", False),
            ("занятия по зоологии", True),
            ("у них запланировано", False),
        ):
            tokens = tokenize(text)
            slot = dict(name="subject", start=tokens[-1].start, end=tokens[-1].end)
            self.assertEqual(tracking.plausible_subject(slot, tokens, {}, []), expected)
