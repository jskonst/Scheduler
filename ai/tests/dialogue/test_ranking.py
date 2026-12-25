import json
import unittest
from unittest.mock import Mock

import numpy as np

from ai.dialogue import LIMIT, History
from ai.dialogue.ranking import Ranker, initialize, keys, resolve
from ai.dialogue.tracking import terms
from ai.model import network
from ai.model.checkpoint import read_weights
from ai.schema import tokenize
from ai.server import parse_request
from ai.training.corpus import normalized
from ai.training.dialogue.history.rollout import held_out
from ai.training.dialogue.ranking.data import Frame, build, context, contrast
from ai.training.dialogue.ranking.train import batches, encode


class RankingTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.train, cls.dev = build(190, 80, 16)
        vocab = terms(cls.train)
        cls.ranker = Ranker(initialize(len(vocab), np.random.default_rng(42)), vocab)

    def test_competing_contexts_are_real(self):
        texts = {normalized(row.example.text) for row in self.train}
        self.assertFalse(texts & held_out())
        self.assertFalse(texts & {normalized(row.example.text) for row in self.dev})
        self.assertEqual(len(self.train), 920)
        repeats = 0
        for row in self.train:
            self.assertLess(row.index, max(1, len(row.history.topics)))
            if row.mode == "restore":
                self.assertEqual(row.example.question, row.history.topics[row.index])
                if row.example.question in row.history.topics[: row.index]:
                    repeats += 1
        self.assertGreater(repeats, 0)
        self.assertTrue(any(row.index >= 8 for row in self.train))

    def test_distinguishes_same_topic_without_sending_names(self):
        h = context(
            [
                Frame("first", ("2/621", "среда", "алгебра")),
                Frame("last", ("2/621", "четверг", "физика")),
                Frame("first", ("2/612", "среда", "алгебра")),
            ]
        )
        self.assertEqual(h.changes, (0, 6, 1))
        self.assertNotIn("621", repr(h))
        self.assertNotIn("физика", repr(h))
        rows = keys(h)
        self.assertFalse(np.array_equal(rows[0], rows[2]))
        self.assertFalse(rows[3:].any())
        out = self.ranker.predict(tokenize("верни первый вопрос"), h)
        self.assertLess(out["index"], 3)
        for changes in [[0, 5], [0, 8, 2], [1, 0, 0], [0, False, 2], [0, "физика", 1]]:
            with self.assertRaises(ValueError):
                parse_request(
                    None,
                    {
                        "text": "первый вопрос",
                        "history": dict(vars(h), topics=list(h.topics), changes=changes),
                    },
                )

    def test_paired_examples_change_the_right_context(self):
        examples = contrast(self.train, 275)
        originals = {id(r.example): r for r in self.train}
        self.assertTrue(examples)
        for sample in examples:
            original = originals[id(sample.example)]
            self.assertNotEqual(original.index, sample.index)
            self.assertEqual(original.history.last, sample.history.last)
            self.assertCountEqual(original.history.topics, sample.history.topics)
            if sample.selector == "back":
                bit = next(
                    i for i, key in enumerate(("group", "date", "subject")) if sample.sources[key] == "back"
                )
                matches = [i for i, v in enumerate(sample.history.changes) if v & (1 << bit)]
                self.assertEqual(matches[0], sample.index)
            else:
                matches = [i for i, v in enumerate(sample.history.topics) if v == sample.example.question]
                self.assertEqual(matches[0 if sample.selector == "recent" else -1], sample.index)

    def test_gradient_and_padding(self):
        rows = [r for r in self.train if r.index > 0][:16]
        inputs, labels, states = next(batches(encode(self.ranker, rows)))
        params = self.ranker.params
        grad = network.gradients(params, inputs, labels, None, states)["pointer"]
        i = np.unravel_index(abs(grad).argmax(), grad.shape)
        weight = params["pointer"]
        old = weight[i]

        def loss():
            pred, _ = network.forward(params, inputs, keys=states)
            probs = pred[-1]
            self.assertEqual(probs.shape, (len(rows), LIMIT))
            self.assertFalse(probs[~states.any(axis=-1)].any())
            return -np.log(probs[np.arange(len(rows)), labels[-1]]).mean()

        weight[i] = old + 0.01
        plus = loss()
        weight[i] = old - 0.01
        minus = loss()
        weight[i] = old
        self.assertGreater(abs(grad[i]), 0.0001)
        self.assertAlmostEqual(float(grad[i]), float((plus - minus) / 0.02), delta=0.0001)

    def test_invalid_key_size(self):
        data = {"ranker." + k: v for k, v in self.ranker.params.items()}
        data["ranker.vocab"] = json.dumps(self.ranker.vocab)
        data["ranker.pointer"] = data["ranker.pointer"][:, :-1]
        with self.assertRaises(ValueError):
            read_weights(data, "ranker.")

    def test_other_actions_and_ambiguity_pass_through(self):
        ranker = Mock()
        h = History(last="count", topics=("count",), subject_active=True)
        for intent, text in (
            ("reminder", "напомни про первую"),
            ("unknown", "отмени урок"),
            ("schedule", "верни дату или предмет"),
            ("change_group", "смени группу"),
        ):
            prior = {"actions": [{"intent": intent, "slots": []}]}
            self.assertIs(resolve(prior, ranker, tokenize(text), h), prior)
        ranker.predict.assert_not_called()
