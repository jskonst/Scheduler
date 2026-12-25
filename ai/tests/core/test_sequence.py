import tempfile
import unittest
from pathlib import Path

import numpy as np

from ai.evaluation.compare import cases, error_reason
from ai.model import features, network, sequence
from ai.runtime import Model
from ai.schema import INTENTS, TAGS, decode
from ai.training.corpus import annotate, held_dialogues, normalized
from ai.training.dialogue.history.rollout import held_out


class SequenceTest(unittest.TestCase):
    def setUp(self):
        self.rows = [
            annotate("free schedule посмотри пары на {date:завтра}"),
            annotate("free note добавь к паре {note:сдать текст}"),
            annotate("free schedule покажи пары | export и выгрузи {format:PDF}"),
        ]
        self.params = sequence.estimate(self.rows * 40)

    def decode(self, probabilities, intent="schedule", other="note"):
        action = np.zeros((len(probabilities), len(INTENTS)), dtype=np.float32)
        action[:, INTENTS.index(intent)] = probabilities
        action[:, INTENTS.index(other)] = 1 - np.asarray(probabilities)
        slots = np.zeros((len(action), len(TAGS)), dtype=np.float32)
        slots[:, 0] = 1
        choices, _, trust = sequence.resolve(action, slots, **self.params)
        return [INTENTS[i] for i in choices], trust

    def test_isolated_switch_and_two_actions(self):
        choices, trust = self.decode([0.99, 0.99, 0.4, 0.99])
        self.assertEqual(choices, ["schedule"] * 4)
        self.assertGreater(trust, 0.7)
        choices, _ = self.decode([0.99, 0.99, 0.001, 0.001], other="export")
        self.assertEqual(choices, ["schedule", "schedule", "export", "export"])

    def test_uncertain_write_stays_uncertain(self):
        choices, trust = self.decode([0.01, 0.01, 0.6, 0.01])
        self.assertEqual(choices, ["note"] * 4)
        self.assertLess(trust, 0.7)

    def test_checkpoint_roundtrip_and_legacy(self):
        vocab = features.vocabulary(self.rows)
        base = network.initialize(len(vocab), np.random.default_rng(42), questions=True)
        with tempfile.TemporaryDirectory() as folder:
            for index, params in enumerate([base, {**base, **self.params}]):
                path = Path(folder) / f"{index}.npz"
                model = Model(params, vocab)
                model.save(path)
                self.assertEqual(model.parse("где пара"), Model.load(path).parse("где пара"))
            path = Path(folder) / "invalid.npz"
            self.params["transitions"][0, 0] = -1
            Model({**base, **self.params}, vocab).save(path)
            self.assertRaises(ValueError, Model.load, path)

    def test_question_and_intent_agree_without_losing_parameters(self):
        for phrase, want in [
            ("free schedule что идёт в данный момент у {group:ИВ-23}", "next_lesson"),
            ("free schedule что там {date:в четверг}", "schedule"),
            ("free teacher что ведёт {teacher:Новиков}", "teacher"),
        ]:
            row = annotate(phrase)
            result = dict(
                actions=decode(row.tokens, row.intents, row.tags),
                question_confidence=0.98,
                question="current",
            )
            sequence.reconcile(row.tokens, result)
            self.assertEqual(result["actions"][0]["intent"], want)
            self.assertEqual(len(result["actions"][0]["slots"]), 1)

    def test_personal_statement_is_not_a_note_payload(self):
        for phrase, count in [
            ("приду и {note:оформлю доклад}", 0),
            ("не сохраняй {note:закончить отчёт}", 1),
            ("{note:решить примеры}", 1),
        ]:
            row = annotate("free unknown " + phrase)
            result = dict(actions=decode(row.tokens, row.intents, row.tags))
            sequence.reconcile(row.tokens, result)
            self.assertEqual(len(result["actions"][0]["slots"]), count)

    def test_strict_outcomes(self):
        actions = [{"intent": "schedule", "slots": [], "start": 0, "end": 7}]
        row = dict(expected=actions, question="count")
        result = dict(actions=actions, question="count", confidence=0.7, question_confidence=0.7)
        for changes, outcome in [
            ({}, "correct"),
            ({"question": "first"}, "question"),
            ({"question_confidence": 0.69}, "confidence"),
            ({"confidence": 0.2}, "confidence"),
            ({"actions": [dict(actions[0], end=6)]}, "span"),
            ({"actions": [dict(actions[0], intent="note")]}, "intent"),
        ]:
            row["candidate"] = {**result, **changes}
            self.assertEqual(error_reason(row, "candidate", 0.7), outcome)

    def test_new_holdout_is_reserved(self):
        queries = {normalized(row.text) for _, row in cases()["field16"]}
        dialogue = held_dialogues()
        self.assertEqual((len(queries), len(dialogue)), (90, 2046))
        self.assertFalse(queries & dialogue)
        self.assertTrue((queries | dialogue) <= held_out())
