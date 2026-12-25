import random
import tempfile
import unittest
from pathlib import Path

import numpy as np

from ai import dialogue
from ai.dialogue import MODES, Dialogue, History
from ai.model import features, network
from ai.runtime import Model
from ai.schema import INTENTS, QUESTIONS
from ai.server import parse_request
from ai.training.corpus import annotate, lines, normalized
from ai.training.dialogue.history.data import build, make_turn, reserved_texts
from ai.training.dialogue.history.train import fit


class DialogueTest(unittest.TestCase):
    def test_substitutions_preserve_word_boundaries(self):
        values = {"date": ["в пятницу"], "minutes": ["полчаса"], "group": ["4/148"]}
        for template, expected in [
            ("окна {date}", "окна в пятницу"),
            ("посмотри на {date}", "посмотри в пятницу"),
            ("{minutes} минимум", "полчаса минимум"),
            ("{minutes} минут", "полчаса"),
        ]:
            turn = make_turn(History("gaps"), "carry", [("*", template)], values, random.Random(1), False)
            self.assertEqual(turn.example.text, expected)

    def test_dialogue_splits_and_training(self):
        train, dev = build(count=60)
        held = reserved_texts()
        self.assertEqual(len(lines("evaluation/dialogue/unseen.tsv")), 96)
        self.assertEqual(len(lines("evaluation/dialogue/legacy.tsv")), 32)
        self.assertEqual(len(lines("evaluation/dialogue/recheck.tsv")), 64)
        dev_text = {normalized(t.example.text) for c in dev for t in c}
        self.assertFalse(held & dev_text)
        for chain in train:
            self.assertEqual(len(chain), 5)
            state = History()
            for turn in chain:
                self.assertEqual(turn.history, state)
                self.assertNotIn(normalized(turn.example.text), held | dev_text)
                if turn.mode in ("carry", "own", "detail"):
                    self.assertEqual(turn.example.question, state.last)
                state = turn.advance()
        rows = [t for c in train for t in c]
        _, _, branch = fit(rows, dev[0], 42, 1)
        initial = dialogue.initialize(len(branch.vocab), np.random.default_rng(42))
        for kind in QUESTIONS:
            idx = branch.vocab["last:" + kind]
            if any(t.history.last == kind for t in rows):
                self.assertFalse(np.array_equal(branch.params["embedding"][idx], initial["embedding"][idx]))

    def test_history_contract(self):
        for history in (
            None,
            [],
            {},
            {"last": "bogus"},
            {"last": "count", "previous": "admin"},
            {"last": "day", "selected": 1},
            {"last": "day", "pending": "password"},
            {"last": "last", "user": 123},
            {"last": "day", "duration": "true"},
        ):
            with self.assertRaises(ValueError):
                parse_request(None, {"text": "а завтра", "history": history})
        with self.assertRaises(ValueError):
            parse_request(None, {"text": "а завтра", "history": {"last": "day"}, "context": "setup"})

    def test_keep_unrelated_intents_and_refine_calendar_date(self):
        history = History("count", "gaps")
        date = dict(name="date", start=9, end=16)
        action = dict(intent="schedule", start=0, end=16, slots=[date])
        turn = dict(
            question="count",
            confidence=0.97,
            question_confidence=0.93,
            relation="carry",
            actions=[dict(action, slots=[dict(date, start=0)])],
        )
        base = dict(confidence=0.95, actions=[action], question="day")
        result = dialogue.combine(base, turn, history)
        self.assertEqual(result["question"], "count")
        self.assertEqual(result["actions"], [action])
        for intent in ("change_group", "daily_off", "unknown", "export"):
            other = dict(confidence=0.99, actions=[dict(action, intent=intent, slots=[])])
            self.assertEqual(dialogue.combine(other, dict(turn, relation="follow"), history), other)
        self.assertEqual(dialogue.combine(base, dict(turn, confidence=0.5), history), base)

    def test_checkpoint_and_context_isolation(self):
        rng = np.random.default_rng(13)
        item = annotate("free schedule.count сколько пар")
        vocab = features.vocabulary([item])
        params = network.initialize(len(vocab), rng, questions=True)
        params["action.bias"][INTENTS.index("schedule")] = 50
        params["question.bias"][QUESTIONS.index("count")] = 50
        params["slot.bias"][0] = 50
        branch_vocab = dialogue.vocabulary([item])
        branch = dialogue.initialize(len(branch_vocab), rng)
        branch["slot.bias"][0] = 50
        branch["action.bias"][MODES.index("carry")] = 50
        branch["question.bias"][QUESTIONS.index("lunch")] = 50
        base = Model(params, vocab)
        model = Model(params, vocab, Dialogue(branch, branch_vocab))
        self.assertNotEqual(base.version, model.version)
        with tempfile.TemporaryDirectory() as work:
            path = Path(work) / "model.npz"
            model.save(path)
            restored = Model.load(path)
            self.assertEqual(restored.version, model.version)
            plain = restored.parse(item.text)
            self.assertEqual(plain["question"], "count")
            payload = {"text": item.text, "history": {"last": "lunch", "previous": "first"}}
            self.assertEqual(parse_request(restored, payload)["relation"], "carry")
            self.assertEqual(parse_request(restored, payload)["question"], "lunch")
            self.assertEqual(restored.parse(item.text, history=History("day")), plain)
            self.assertEqual(restored.parse(item.text), plain)
            self.assertEqual(parse_request(base, payload), base.parse(item.text))
            branch["embedding"][1] += 1
            invalid = Path(work) / "altered.npz"
            model.save(invalid)
            with self.assertRaisesRegex(ValueError, "version"):
                Model.load(invalid)
