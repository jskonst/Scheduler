import tempfile
import unittest
from collections import Counter
from pathlib import Path

import numpy as np

from ai import dialogue
from ai.dialogue import LIMIT, History, memory
from ai.model import features, network
from ai.runtime import Model
from ai.server import parse_request
from ai.training.corpus import lines, normalized
from ai.training.dialogue.history import sequences
from ai.training.dialogue.history.data import reserved_texts
from ai.training.dialogue.history.train import fit


class MemoryTest(unittest.TestCase):
    def test_long_dialogues(self):
        training, validation = sequences.build(count=64)
        self.assertEqual(Counter(map(len, training)), {k: 8 for k in range(8, 16)})
        held = reserved_texts()
        for filename in ("long", "extended"):
            records = [row.split("\t") for row in lines(f"evaluation/dialogue/{filename}.tsv")]
            self.assertEqual(
                Counter(Counter(row[0] for row in records).values()), {k: 2 for k in range(8, 16)}
            )
            for row in records:
                self.assertEqual(len(row), 8)
                self.assertNotIn(normalized(row[1]), held)
                held.add(normalized(row[1]))
        dev_text = {normalized(s.example.text) for chain in validation for s in chain}
        self.assertFalse(held & dev_text)
        for chain in training:
            frames = []
            self.assertTrue(any(step.reference for step in chain))
            self.assertIn(chain[1].mode, ("carry", "repair"))
            for step in chain:
                self.assertEqual(step.history, sequences.state(frames))
                self.assertNotIn(normalized(step.example.text), held | dev_text)
                if step.reference:
                    self.assertEqual(step.reference, step.history.topics.index(step.example.question) + 1)
                sequences.advance(step, frames)

    def test_server_limits_history(self):
        for topics in ("day", [1], ["count"], [["day"]], ["day"] * (LIMIT + 1), ["day", "first"]):
            with self.assertRaises(ValueError):
                parse_request(None, {"text": "а завтра", "history": {"last": "day", "topics": topics}})

    def test_pointer_gradient_and_padding(self):
        rng = np.random.default_rng(42)
        params = memory.initialize(5, rng)
        histories = [
            History("count", "first", topics=("count", "first", "count", "last")),
            History("first", topics=("first",)),
        ]
        keys = memory.keys(histories)
        inputs = features.batch([[[1], [3, 5]], [[2]]])
        labels = (
            np.zeros(inputs.shape[:2], dtype=int),
            np.zeros(inputs.shape[:2], dtype=int),
            np.array([-1, -1]),
            np.array([3, -1]),
        )
        grad = network.gradients(params, inputs, labels, None, keys)
        probs = network.forward(params, inputs, keys=keys)[0][-1]
        self.assertEqual(probs[1, 0], 1)
        self.assertFalse(probs[0, 4:].any())
        self.assertFalse(keys[0, 2, -1])
        self.assertTrue(keys[0, 0, -1])
        for name in ("pointer", "embedding"):
            index = np.unravel_index(abs(grad[name]).argmax(), grad[name].shape)
            self.assertGreater(abs(grad[name][index]), 0.0001)
            saved = params[name][index]
            losses = []
            for eps in (0.002, -0.002):
                params[name][index] = saved + eps
                preds = network.forward(params, inputs, keys=keys)[0]
                loss = -np.log(preds[-1][0, 3])
                loss -= sum(np.log(p[:, :, 0][inputs[:, :, 0] > 0]).mean() for p in preds[:2])
                losses.append(loss)
            params[name][index] = saved
            self.assertAlmostEqual(
                float(grad[name][index]), float(losses[0] - losses[1]) / 0.004, delta=0.001
            )

    def test_training_and_reload(self):
        train, dev = sequences.build(count=16)
        rows = [s for c in train for s in c]
        _, _, branch = fit(rows, dev[0], 42, 1, long=True)
        initial = memory.initialize(len(branch.vocab), np.random.default_rng(42))
        self.assertFalse(np.array_equal(branch.params["pointer"], initial["pointer"]))
        rng = np.random.default_rng(1)
        vocab = branch.vocab
        short = dialogue.Dialogue(dialogue.initialize(len(vocab), rng), vocab)
        params = network.initialize(len(vocab), rng, questions=True)
        previous = Model(params, vocab, short)
        current = Model(params, vocab, short, branch)
        text = "покажи пары на завтра"
        self.assertNotEqual(current.version, previous.version)
        self.assertEqual(previous.parse(text)["actions"], current.parse(text)["actions"])
        with tempfile.TemporaryDirectory() as folder:
            for model in (previous, current):
                path = Path(folder) / (model.version + ".npz")
                model.save(path)
                loaded = Model.load(path)
                payload = {
                    "text": text,
                    "history": {"last": "first", "previous": "day", "topics": ["first", "day"]},
                }
                self.assertEqual(parse_request(model, payload), parse_request(loaded, payload))

    def test_conflicting_predictions_do_not_force_a_follow_up(self):
        history = History("span", topics=("span",))
        action = {"intent": "schedule", "slots": []}
        mixed = dict(actions=[action, {"intent": "next_lesson", "slots": []}], confidence=0.65)
        turn = dict(
            relation="follow", actions=[action], question="last", confidence=0.99, question_confidence=0.78
        )
        self.assertEqual(memory.resolve(mixed, turn, history), mixed)
        strong = dict(
            actions=[action], relation="follow", question="day", confidence=0.96, question_confidence=0.97
        )
        weak = dict(turn, relation="recall", reference=1, confidence=0.55)
        self.assertEqual(memory.resolve(strong, weak, history), strong)
        boundary = dict(turn, relation="pass")
        self.assertEqual(memory.resolve(strong, boundary, history)["confidence"], 0)

    def test_absent_topic_cannot_be_substituted(self):
        h = History("gaps", "last", topics=("gaps", "last"))
        action = {"intent": "schedule", "slots": []}
        turn = dict(
            relation="recall",
            reference=2,
            actions=[action],
            question="count",
            confidence=0.99,
            question_confidence=0.99,
        )
        result = memory.resolve(dict(actions=[action], confidence=0.99), turn, h)
        self.assertEqual(result["confidence"], 0)
        self.assertNotIn("reference", result)
