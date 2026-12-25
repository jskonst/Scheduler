import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np

from ai import dialogue
from ai.dialogue import History, doubts, memory
from ai.dialogue.confidence import Judge, initialize, sigmoid
from ai.evaluation.dialogues import decision_score
from ai.model import network
from ai.runtime import Model
from ai.schema import tokenize
from ai.training.corpus import normalized
from ai.training.dialogue.confidence.collect import collect
from ai.training.dialogue.confidence.samples import build
from ai.training.dialogue.confidence.train import calibration, fit, scale
from ai.training.dialogue.history.rollout import held_out


class ConfidenceTest(unittest.TestCase):
    def test_splits(self):
        groups = build(715, 350, 60)
        excluded = held_out()
        for samples in groups.values():
            texts = {normalized(s.turn.example.text) for s in samples}
            self.assertFalse(excluded & texts)
            excluded.update(texts)
        self.assertEqual(
            {s.label for s in groups["train"]}, {"direct", "outside", "group", "date", "kind", "minutes"}
        )

    def test_monotonic_calibration(self):
        logits = np.array([-10.0, -10.0, -10.0, -10.0, 9.0, 9.0, 9.0, 9.0])
        truth = np.array([0.0, 0.0, 1.0, 0.0, 1.0, 1.0, 0.0, 1.0])
        slope, bias = scale(logits, truth)
        self.assertGreater(slope, 0)
        baseline = calibration(sigmoid(logits), truth)
        after = calibration(sigmoid(slope * logits + bias), truth)
        self.assertLess(after["brier"], baseline["brier"])
        self.assertLess(after["ece"], baseline["ece"])
        self.assertEqual(calibration([0, 1], [0, 1])["brier"], 0)
        self.assertRaises(ValueError, scale, logits, np.ones(8))

    def test_reliability_only_vetoes_ambiguous_reads(self):
        judge = Judge(initialize(1, np.random.default_rng(42)), {"a": 1})
        h = History("lunch", duration=True, topics=("lunch",), evidence="other_minutes")
        action = dict(intent="schedule", start=0, end=17, slots=[])
        base = dict(
            schema=1,
            version="1" * 64,
            confidence=0.99,
            question_confidence=0.99,
            relation="carry",
            question="lunch",
            actions=[action],
        )
        tokens = tokenize("мне нужно подольше")
        with patch.object(judge, "assess", return_value=(0.09, "minutes", 0.98)):
            r = judge.resolve(base, tokens, h, [base])
            self.assertEqual(r["conflict"], "ask_minutes")
            self.assertEqual(r["reliability"], 0.09)
            self.assertNotIn("conflict", base)
            locked = {**base, "conflict": "ask_date"}
            self.assertIs(judge.resolve(locked, tokens, h, [base]), locked)
            explicit = {**base, "actions": [{**action, "slots": [{"name": "minutes", "start": 2, "end": 4}]}]}
            self.assertNotIn("conflict", judge.resolve(explicit, tokenize("а 42 минуты"), h, [base]))
            write = {**base, "actions": [{**action, "intent": "daily_off"}]}
            self.assertIs(judge.resolve(write, tokens, h, [base]), write)
        for trust, field, score in ((0.8, "kind", 0.98), (0.2, "group", 0.66), (0.1, "outside", 0.99)):
            with patch.object(judge, "assess", return_value=(trust, field, score)):
                self.assertNotIn("conflict", judge.resolve(base, tokens, h, [base]))

    def test_replay_checks_identity(self):
        row = dict(
            Case=1,
            Before={"Date": "2026-12-22"},
            Want={},
            Tag="regular",
            Text="а дальше",
            Match=False,
            Resolved=True,
            Network=dict(confidence=0.97, question_confidence=0.92),
        )
        after = dict(row, Resolved=False, Network=dict(reliability=0.18))
        result = decision_score([row], [after])
        self.assertLess(result["calibrated"]["brier"], result["raw"]["brier"])
        self.assertEqual(result["wrong_withheld"], 1)
        self.assertRaises(ValueError, decision_score, [row], [dict(after, Case=2)])

    def test_training_and_frozen_checkpoint(self):
        rng = np.random.default_rng(42)
        groups = build(19, 72, 24)
        vocab = dialogue.vocabulary([sample.turn for sample in groups["train"]])
        for code in dialogue.EVIDENCE:
            vocab["fact:" + code] = len(vocab) + 1
        old = Model(
            network.initialize(len(vocab), rng, questions=True),
            vocab,
            dialogue.Dialogue(dialogue.initialize(len(vocab), rng), vocab),
            memory.Memory(memory.initialize(len(vocab), rng), vocab),
            memory.Memory(memory.initialize(len(vocab), rng), vocab),
            doubts.Clarifier(doubts.initialize(len(vocab), rng), vocab),
        )
        weights = old.params["embedding"].copy()
        terms, arrays = collect(old, groups)
        for name in groups:
            targets = arrays[name + "_y"]
            targets[:, 2] = 1
            targets[:, 0] = np.arange(len(targets)) % 2
        judge, _ = fit(arrays, terms, 12, 1)
        self.assertFalse(
            np.array_equal(judge.params["input"], initialize(len(terms), np.random.default_rng(12))["input"])
        )
        new = Model(old.params, vocab, old.conversation, old.recall, old.recovery, old.clarifier, judge)
        self.assertNotEqual(new.version, old.version)
        self.assertTrue(np.array_equal(weights, old.params["embedding"]))
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "model.npz"
            new.save(path)
            model = Model.load(path)
            h = History("first", topics=("first",))
            text = "что у них завтра"
            self.assertEqual(new.parse(text, history=h), model.parse(text, history=h))
            self.assertEqual(old.parse(text)["actions"], model.parse(text)["actions"])
            self.assertNotIn("reliability", model.parse(text, context="setup"))
            json.dumps(model.parse(text, history=h), allow_nan=False)
            with np.load(path, allow_pickle=False) as data:
                damaged = dict(data)
            damaged["judge.scale"][0] = -1
            np.savez(path, **damaged)
            self.assertRaises(ValueError, Model.load, path)
