import tempfile
import unittest
from pathlib import Path

import numpy as np

from ai import dialogue
from ai.model import features, network, sequence
from ai.runtime import Model
from ai.schema import tokenize
from ai.training.blend import mix
from ai.training.corpus import annotate


class AverageTest(unittest.TestCase):
    def setUp(self):
        rows = [annotate("free schedule {date:завтра} {group:ТГ-21}")] * 2
        vocab = features.vocabulary(rows)
        old = {key: len(vocab) + 1 - index for key, index in vocab.items()}
        params = dict(
            **network.initialize(len(vocab), np.random.default_rng(42), questions=True),
            **sequence.estimate(rows)
        )
        self.base = Model(params, old)
        self.anchor = Model(dict(params, embedding=params["embedding"].copy()), vocab)
        self.request = dict(
            actions=[dict(intent="schedule", slots=[])],
            confidence=0.99,
            question="count",
            question_confidence=0.98,
        )
        self.h = dialogue.History(last="count")

    def test_mix_by_term_and_roundtrip(self):
        previous = self.anchor.params["embedding"].copy()
        candidate = mix(self.anchor, self.base, self.anchor, 0.25, 0.25)
        for key, i in self.anchor.vocab.items():
            value = self.base.params["embedding"][self.base.vocab[key]]
            np.testing.assert_allclose(
                candidate.params["embedding"][i], 0.75 * previous[i] + 0.25 * value, atol=1e-6
            )
        np.testing.assert_array_equal(self.anchor.params["embedding"], previous)
        with self.assertRaises(ValueError):
            mix(self.anchor, self.base, self.anchor, 0.6, 0.7)
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "model.npz"
            attached = Model(candidate.params, candidate.vocab, reader=self.base)
            attached.save(path)
            restored = Model.load(path)
            self.assertNotEqual(candidate.version, restored.version)
            self.assertEqual(restored.version, attached.version)
            self.assertEqual(restored.reader.version, self.base.version)

    def test_reader_cannot_adopt_writes_or_lose_explicit_group(self):
        write = dict(actions=[dict(intent="change_group", slots=[])], confidence=0.96)
        tokens = tokenize("сделай группу основной")
        self.assertFalse(dialogue.needs_support(tokens, self.h, write))
        self.assertFalse(dialogue.prefer_reader(tokens, self.h, self.request, write))
        base = dict(
            self.request, actions=[dict(intent="schedule", slots=[dict(name="group", start=0, end=5)])]
        )
        self.assertFalse(dialogue.prefer_reader(tokenize("ТГ-21"), self.h, base, self.request))

    def test_reader_preserves_date_modifiers(self):
        for prefix, expect in [("следующий", False), ("будет", True)]:
            tokens = tokenize(prefix + " вторник")

            def result(i):
                slot = dict(name="date", start=tokens[i].start, end=tokens[-1].end)
                return dict(self.request, actions=[dict(intent="schedule", slots=[slot])])

            self.assertEqual(dialogue.prefer_reader(tokens, None, result(0), result(1)), expect)
