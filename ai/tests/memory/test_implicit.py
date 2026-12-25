import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

import numpy as np

from ai.dialogue import History, memory, vocabulary
from ai.dialogue.implicit.resolve import resolve
from ai.model import estimation, features, network, sequence, slot_chains
from ai.model.teacher_spans import refine
from ai.runtime import Model
from ai.schema import INTENTS, decode, tokenize
from ai.training.corpus import annotate


class ReferenceTest(unittest.TestCase):
    def setUp(self):
        self.h = History(last="day", previous="first", topics=("day", "first", "count"), subject_active=True)
        self.model = Mock()

    def predict(self, text, mode, topic, reference=0, history=None, intent="schedule", **extra):
        tokens = tokenize(text)
        actions = decode(tokens, ["schedule"] * len(tokens), ["O"] * len(tokens))
        prediction = dict(
            relation=mode, question=topic, confidence=0.98, question_confidence=0.95, actions=actions
        )
        if reference:
            prediction["reference"] = reference
        self.model.predict.return_value = prediction
        self.original = dict(schema=1, version="demo", actions=[dict(intent=intent, slots=[])], **extra)
        return resolve(self.original, self.model, tokens, history or self.h)

    def test_preserve_list_request(self):
        result = self.predict(
            "Покажи их списком",
            "follow",
            "count",
            relation="follow",
            tracking=dict(group="keep", date="keep", subject="keep"),
            confidence=0.96,
            question_confidence=0.94,
            question="day",
        )
        self.assertIs(result, self.original)

    def test_distinguish_set_from_group_or_time_reference(self):
        for text in (
            "И сколько у них?",
            "Что стоит после неё?",
            "У кого они занимаются?",
            "С какого до какого времени они учатся?",
            "Во сколько у них окно?",
        ):
            self.assertIs(self.predict(text, "follow", "last"), self.original)
        result = self.predict("А какая у них первая из них?", "follow", "first")
        self.assertEqual(result["question"], "first")
        self.assertEqual(result["tracking"]["subject"], "keep")

    def test_change_kind_only(self):
        result = self.predict("А самая первая из них?", "follow", "first")
        self.assertEqual(result["tracking"], dict(group="keep", date="keep", subject="keep"))
        self.assertEqual(result["question"], "first")
        self.assertNotIn("reference", result)

    def test_earlier_topic_requires_an_unambiguous_pointer(self):
        text = "А повтори тот подсчёт"
        result = self.predict(text, "recall", "count", 3)
        self.assertEqual((result["relation"], result["reference"]), ("recall", 3))
        self.assertIs(self.predict(text, "recall", "count", 2), self.original)
        h = History(last="day", previous="count", topics=("day", "count", "count"))
        self.assertIs(self.predict(text, "recall", "count", 2, h), self.original)
        self.assertIs(self.predict(text, "recall", "count", 10), self.original)

    def test_scope_and_explicit_parameters(self):
        result = self.predict("Сколько тогда по всем предметам?", "new", "count")
        self.assertEqual(result["tracking"], dict(group="keep", date="keep", subject="reset"))
        for text in (
            "А у них завтра?",
            "Сколько их у КР-12",
            "Их сколько по географии?",
            "Отмени последнюю из них",
            "Первая или последняя из них?",
            "Сколько таких перерывов?",
        ):
            self.assertIs(self.predict(text, "follow", "count"), self.original)
        for intent in ("note", "reminder", "daily_on", "teacher", "lesson_room"):
            self.assertIs(self.predict("Их сколько?", "follow", "count", intent=intent), self.original)
        self.assertIs(self.predict("А у них?", "follow", "count", conflict="ask_group"), self.original)
        self.assertIs(
            self.predict("А у них?", "follow", "count", history=History(last="day", pending="date")),
            self.original,
        )

    def test_teacher_boundaries_do_not_swallow_neighbouring_fields(self):
        for text, before, expected in (
            ("Скажи, где Петрова Марина Алексеевна?", "Петрова", "Петрова Марина Алексеевна"),
            ("Гущин А В ведёт?", "Гущин", "Гущин А В"),
            ("Сейчас Тихонов Д. Н. занят?", "Тихонов Д. Н. занят", "Тихонов Д. Н."),
            ("когда у Игнатьева занятия", "Игнатьева", "Игнатьева"),
        ):
            start = text.index(before)
            slot = dict(name="teacher", start=start, end=start + len(before))
            action = dict(intent="teacher", start=0, end=len(text), slots=[slot])
            item = refine(dict(actions=[action]), tokenize(text))["actions"][0]["slots"][0]
            self.assertEqual(text[item["start"] : item["end"]], expected)
        self.assertEqual(slot["start"], start)


class EstimatorTest(unittest.TestCase):
    def test_decision_boundary_and_writes(self):
        tokens = tokenize("новая формулировка")
        for bias in (-4.0, 4.0):
            weights = np.zeros(len(estimation.PRIOR), dtype=np.float32)
            weights[0] = bias
            estimator = estimation.Estimator(weights)
            for raw in (0.0, 0.1, 0.6, 0.69, 0.7, 0.71, 0.9, 1.0):
                for intent in ("daily_on", "schedule"):
                    item = dict(confidence=raw, actions=[dict(intent=intent, slots=[])])
                    result = estimator.apply(item, item, tokens, {})
                    self.assertEqual(result["confidence"] >= 0.7, raw >= 0.7)
                    self.assertTrue(0 < result["reliability"] < 1)
                    if intent == "daily_on" or not raw:
                        self.assertLessEqual(result["confidence"], raw)
                    self.assertEqual(item["confidence"], raw)

    def test_old_and_new_weights(self):
        rng = np.random.default_rng(38)
        rows = [annotate("free schedule.first первая пара")]
        vocab = features.vocabulary(rows)
        params = network.initialize(
            len(vocab), rng, questions=True, extra_heads={"track_clause": (*INTENTS, "combined")}
        )
        params.update(sequence.estimate(rows))
        params["slot_edges"] = slot_chains.estimate(rows)
        anchor = Model(params, vocab)
        terms = vocabulary([])
        branch = memory.Memory(memory.initialize(len(terms), rng), terms)
        estimator = estimation.Estimator(estimation.PRIOR.astype(np.float32))
        model = Model(params, vocab, anchor=anchor, implicit=branch, estimator=estimator)
        with tempfile.TemporaryDirectory() as root:
            for current in (model, anchor):
                path = Path(root) / (current.version + ".npz")
                current.save(path)
                restored = Model.load(path)
                self.assertEqual(current.version, restored.version)
                self.assertEqual(restored.parse("когда первая"), current.parse("когда первая"))
            self.assertNotEqual(anchor.version, model.version)
        with self.assertRaises(ValueError):
            estimation.Estimator(np.full(len(estimation.PRIOR), np.nan, dtype=np.float32))
