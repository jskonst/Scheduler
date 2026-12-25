import tempfile
import unittest
from pathlib import Path

import numpy as np

from ai.model import features, network, sequence
from ai.runtime import Model
from ai.schema import INTENTS, TAGS
from ai.training.core import clause_targets
from ai.training.corpus import annotate
from ai.training.refine import fit, mask_words, transfer


class RetrainTest(unittest.TestCase):
    def setUp(self):
        self.rows = [
            annotate("free schedule.day занятия у {group:ИВ-47} {date:завтра}"),
            annotate("free unknown не меняй кабинет на {room:М-409}"),
            annotate("free schedule покажи пары | export и сохрани {format:файлом}"),
        ]
        vocab = features.vocabulary(self.rows * 2)
        params = network.initialize(len(vocab), np.random.default_rng(42), questions=True)
        self.model = Model({**params, **sequence.estimate(self.rows)}, vocab)

    def test_padding_is_not_a_second_intent(self):
        x = np.ones((3, 2, 1))
        x[2, 0] = 0
        y = np.array([[1, 1], [1, 1], [0, 3]])
        np.testing.assert_array_equal(clause_targets(x, y), [1, len(INTENTS)])

    def test_masking_retains_context_subwords_and_padding(self):
        x = np.array([[[1, 2, 3], [1, 4, 2]], [[1, 3, 0], [0, 0, 0]]])
        before = x.copy()
        lexical = np.array([False, False, True, False, True])
        rng = np.random.default_rng(42)
        np.testing.assert_array_equal(mask_words(x, lexical, rng, 0.0), x)
        np.testing.assert_array_equal(
            mask_words(x, lexical, rng, 1.0), [[[1, 0, 3], [1, 0, 0]], [[1, 3, 0], [0, 0, 0]]]
        )
        np.testing.assert_array_equal(x, before)

    def test_transfer_preserves_token_identity(self):
        reverse = {key: len(self.model.vocab) + 1 - i for key, i in self.model.vocab.items()}
        reverse["w:новинка"] = len(reverse) + 1
        params = transfer(self.model, reverse, np.random.default_rng(14))
        for key, i in self.model.vocab.items():
            np.testing.assert_array_equal(
                params["embedding"][reverse[key]], self.model.params["embedding"][i]
            )
        self.assertTrue(np.all(params["embedding"][0] == 0))

    def test_training_and_roundtrip(self):
        old = self.model.params["action"].copy()
        candidate, _, _ = fit(self.model, self.rows * 4, self.rows, 42, 2, 4, 0.001)
        self.assertIn("track_clause", candidate.params)
        self.assertNotEqual(candidate.version, self.model.version)
        self.assertFalse(np.array_equal(old, candidate.params["action"]))
        np.testing.assert_array_equal(old, self.model.params["action"])
        with tempfile.TemporaryDirectory() as root:
            for model in (self.model, candidate):
                path = Path(root) / (model.version + ".npz")
                model.save(path)
                restored = Model.load(path)
                self.assertEqual(restored.version, model.version)
                for item in self.rows:
                    self.assertEqual(restored.parse(item.text), model.parse(item.text))

    def test_clause_cannot_promote_a_write(self):
        probs = np.zeros((2, len(INTENTS)))
        probs[:, INTENTS.index("schedule")] = 0.75
        probs[:, INTENTS.index("lesson_room")] = 0.25
        slots = np.zeros((2, len(TAGS)))
        slots[:, 0] = 1.0
        head = np.zeros(len(INTENTS) + 1)
        head[INTENTS.index("lesson_room")] = 1.0
        labels = sequence.estimate(self.rows)
        original = sequence.resolve(probs, slots, **labels)
        updated = sequence.resolve(probs, slots, **labels, clause=head)
        np.testing.assert_array_equal(original[0], updated[0])
        self.assertEqual(original[2], updated[2])

    def test_partial_unknown_abstains_instead_of_writing(self):
        labels = sequence.estimate(self.rows)
        actions = np.eye(len(INTENTS))[[INTENTS.index("note"), INTENTS.index("unknown")]]
        slots = np.eye(len(TAGS))[[TAGS.index("B-note"), 0]]
        head = np.eye(len(INTENTS) + 1)[-1]
        choices, tags, confidence = sequence.resolve(actions, slots, **labels, clause=head)
        np.testing.assert_array_equal(choices, [INTENTS.index("unknown")] * 2)
        np.testing.assert_array_equal(tags, [0, 0])
        self.assertEqual(confidence, 0.0)
        original, _, _ = sequence.resolve(actions, slots, **labels)
        self.assertEqual(original[0], INTENTS.index("note"))
