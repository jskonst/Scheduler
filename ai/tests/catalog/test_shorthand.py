import tempfile
import unittest
from pathlib import Path

import numpy as np

from ai.dialogue.grounding import Grounder
from ai.dialogue.planning import Planner
from ai.dialogue.shorthand import WIDTH, Shorthand, compact_initials, subject_slots
from ai.model import features, network
from ai.model.catalog import SHAPES, Ranker
from ai.runtime import Model
from ai.schema import tokenize
from ai.server import parse_request
from ai.training.corpus import annotate


def zeros(shapes):
    return {k: np.zeros(shape, np.float32) for k, shape in shapes.items()}


class ShorthandTest(unittest.TestCase):
    def setUp(self):
        vocab = features.vocabulary([annotate("free schedule.day занятия по {subject:геодезии}")])
        self.base = dict(
            params=network.initialize(len(vocab), np.random.default_rng(42), questions=True),
            vocab=vocab,
            catalog=Ranker(zeros(SHAPES)),
            planner=Planner(zeros(Planner.shapes)),
            grounder=Grounder(zeros(Grounder.shapes)),
        )
        self.model = Model(**self.base, shorthand=Shorthand(zeros(Shorthand.shapes)))

    def test_roundtrip(self):
        payload = dict(catalog=[], shorthand=[[0.0] * WIDTH])
        legacy = Model(**self.base)
        self.assertNotEqual(legacy.version, self.model.version)
        self.assertNotIn("nicknames", parse_request(legacy, payload))
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "model.npz"
            self.model.save(path)
            restored = Model.load(path)
            self.assertEqual(restored.version, self.model.version)
            self.assertEqual(parse_request(restored, payload)["nicknames"], [0.5, 0.5])
            with np.load(path) as arrays:
                data = dict(arrays)
            data["shorthand.score"][0] += 1
            np.savez(path, **data)
            with self.assertRaises(ValueError):
                Model.load(path)

    def test_validation(self):
        for rows in (
            [],
            None,
            [[1.1] * WIDTH],
            [[0] * (WIDTH - 1)],
            [[True] * WIDTH],
            [[float("nan")] * WIDTH],
            [[0] * WIDTH] * 13,
        ):
            with self.assertRaises(ValueError):
                parse_request(self.model, dict(catalog=[], shorthand=rows))
        with self.assertRaises(ValueError):
            parse_request(self.model, dict(catalog=[]))
        with self.assertRaises(ValueError):
            parse_request(self.model, dict(catalog=[], shorthand=[[0] * WIDTH], text="test"))

    def test_initials_and_offsets(self):
        text = "Занятия по Б. Ж. Д. в среду у ПР-15?"
        tokens = compact_initials(tokenize(text))
        self.assertEqual(tokens[2].key, "бжд")
        self.assertEqual(text[tokens[2].start : tokens[2].end], "Б. Ж. Д")
        self.assertEqual(tokens[4].key, "в")
        self.assertEqual(text[tokens[-2].start : tokens[-2].end], "ПР-15")
        output = subject_slots(dict(actions=[dict(intent="schedule", slots=[])]), tokens)
        self.assertEqual(
            output["actions"][0]["slots"], [dict(name="subject", start=tokens[2].start, end=tokens[2].end)]
        )
        teacher = tokenize("Пары у Сидоровой А. В.")
        self.assertEqual(compact_initials(teacher), teacher)

    def test_slot_safety(self):
        words = tokenize("У ПР-15 сколько пар по физухе")
        for intent in ("change_group", "register", "schedule"):
            slot = dict(name="university", start=words[-1].start, end=words[-1].end)
            result = dict(actions=[dict(intent=intent, slots=[dict(name="group"), slot])])
            subject_slots(result, words)
            self.assertEqual(slot["name"], "subject" if intent == "schedule" else "university")
