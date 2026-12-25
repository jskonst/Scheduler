import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np

from ai import dialogue
from ai.dialogue import History, doubts, memory
from ai.evaluation.dialogues import clarification_score
from ai.model import network
from ai.runtime import Model
from ai.schema import tokenize
from ai.server import parse_request
from ai.training.corpus import lines, normalized
from ai.training.dialogue.doubts.train import build, train
from ai.training.dialogue.history.rollout import held_out


class ClarifierTest(unittest.TestCase):
    def test_splits_and_counterfactuals(self):
        rows, dev = build(413, 900, 60)
        held = held_out()
        phrases = {normalized(row.example.text) for row in rows}
        self.assertFalse(phrases & (held | {normalized(row.example.text) for row in dev}))
        for name, count in (("conflicts", 184), ("blind", 100)):
            texts = {
                normalized(line.split("\t")[1]) for line in lines("evaluation/dialogue/" + name + ".tsv")
            }
            self.assertEqual(len(texts), count)
            self.assertTrue(texts <= held)
        labels = {row.mode for row in rows}
        self.assertEqual(labels, set(doubts.MODES))
        for i, t in enumerate(rows):
            if t.mode.startswith("check_"):
                other = rows[i + 1]
                self.assertEqual(other.example, t.example)
                self.assertEqual(t.history.codes(), other.history.codes())
                self.assertNotEqual(t.history.evidence, other.history.evidence)
                self.assertEqual(other.mode, t.mode.replace("check_", "agree_"))

    def test_checkpoint_roundtrip(self):
        rng = np.random.default_rng(42)
        rows, dev = build(2, 150, 12)
        _, _, branch = train(rows, dev, 2, 1)
        vocab = dialogue.vocabulary(rows)
        old = Model(
            network.initialize(len(vocab), rng, questions=True),
            vocab,
            dialogue.Dialogue(dialogue.initialize(len(vocab), rng), vocab),
            memory.Memory(memory.initialize(len(vocab), rng), vocab),
            memory.Memory(memory.initialize(len(vocab), rng), vocab),
        )
        model = Model(old.params, vocab, old.conversation, old.recall, old.recovery, branch)
        self.assertNotEqual(model.version, old.version)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "model.npz"
            model.save(path)
            loaded = Model.load(path)
            self.assertEqual(model.version, loaded.version)
            text = "та же группа ПИ-41"
            h = History("count", topics=("count",), evidence="other_group")
            self.assertEqual(loaded.parse(text, history=h), model.parse(text, history=h))
            self.assertEqual(loaded.parse(text)["actions"], old.parse(text)["actions"])
            self.assertEqual(loaded.parse(text, "setup")["actions"], old.parse(text, "setup")["actions"])
        with self.assertRaises(ValueError):
            parse_request(model, {"text": "а завтра", "history": {"last": "day", "evidence": "ПИ-41"}})

    def test_check_requires_history_and_reference(self):
        branch = doubts.Clarifier({}, {})
        action = dict(intent="schedule", slots=[dict(name="date", start=3, end=9)])
        base = dict(schema=1, version="1" * 64, confidence=0.99, actions=[action], question="count")
        h = History("count", topics=("count",), evidence="other_date")

        def predict(*_):
            return dict(relation="check_date", confidence=0.96, certainty=0.98, actions=[action])

        with patch.object(branch, "predict", predict):
            text = tokenize("тот же день пятница")
            self.assertIs(branch.resolve(base, text, History("count")), base)
            self.assertIs(branch.resolve(base, tokenize("тогда пятница"), h), base)
            self.assertEqual(branch.resolve(base, text, h)["conflict"], "check_date")
            write = {**base, "actions": [{"intent": "daily_on"}]}
            self.assertIs(branch.resolve(write, text, h), write)

    def test_emphasis_is_not_identity(self):
        for phrase in ("я же говорил про другую дату", "время же полчаса", "ту же группу замени на 1/201"):
            self.assertFalse(doubts.refers_to_previous(tokenize(phrase)))
        for phrase in ("у той же группы", "столько же минут", "на прежнюю дату", "у них же", "там же"):
            self.assertTrue(doubts.refers_to_previous(tokenize(phrase)))

    def test_pair_requires_both_turns(self):
        ask = dict(Case=1, Match=True, Want={"Pending": "group"}, Got={"Pending": "group"}, Resolved=False)
        reply = dict(Case=1, Match=False, Want={}, Got={"Pending": ""}, Resolved=True, Tag="reply")
        self.assertEqual(clarification_score([ask, reply])["solved"], 0)
        self.assertEqual(clarification_score([ask, dict(reply, Match=True)])["solved"], 1)
        with self.assertRaises(ValueError):
            clarification_score([ask, dict(reply, Case=2)])
        unsure = dict(ask, Tag="unsure", Want={"Pending": "review"})
        self.assertEqual(clarification_score([unsure, dict(reply, Tag="clear", Match=True)])["solved"], 1)
        with self.assertRaises(ValueError):
            clarification_score([unsure, dict(reply, Tag="opening")])
