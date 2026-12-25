import json
import unittest
from unittest.mock import Mock

import numpy as np

from ai.dialogue import History, tracking, transition
from ai.evaluation.transitions import unseen_pairs
from ai.model import network
from ai.model.checkpoint import read_weights
from ai.schema import tokenize
from ai.training.corpus import normalized
from ai.training.dialogue.history.rollout import held_out
from ai.training.dialogue.tracking.train import batches
from ai.training.dialogue.transition.data import build, ordinal_sets
from ai.training.dialogue.transition.train import encode, measure


class TransitionTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.train, cls.dev, cls.sizes = build(3789, 24, 560, 82)
        vocab = tracking.terms(cls.train)
        cls.branch = transition.Transition(
            transition.initialize(len(vocab), np.random.default_rng(42)), vocab
        )

    def test_isolation_and_targets(self):
        texts = {normalized(row.example.text) for row in self.train}
        self.assertTrue(texts.isdisjoint(held_out()))
        self.assertTrue(texts.isdisjoint(normalized(row.example.text) for row in self.dev))
        self.assertEqual(len(self.train), sum(self.sizes.values()))
        self.assertEqual({row.mode for row in self.train}, set(transition.MODES))
        for row in self.train:
            if not row.history.topics:
                continue
            key = row.selector
            if key == "back":
                key = next(k for k in tracking.FIELDS if row.sources[k] == "back")
            self.assertEqual(transition.locate(row.history, key, row.example.question), row.index)

    def test_permutation_equivariance(self):
        pairs = unseen_pairs(442, 2)
        self.assertEqual(len(pairs), 60)
        for a, b in pairs:
            self.assertNotEqual(a.index, b.index)
            self.assertEqual(self.branch.inputs(a.tokens, a.history), self.branch.inputs(b.tokens, b.history))
            for row in (a, b):
                key = row.selector
                if key == "back":
                    key = next(k for k in tracking.FIELDS if row.sources[k] == "back")
                self.assertEqual(transition.locate(row.history, key, row.example.question), row.index)

    def test_same_history_distinct_commands(self):
        forbidden = held_out()
        rows = ordinal_sets(32, 70, forbidden)
        self.assertEqual(len(rows), 210)
        for first, last, fresh in zip(*[iter(rows)] * 3, strict=True):
            self.assertEqual(first.history, last.history)
            self.assertEqual(first.history, fresh.history)
            self.assertGreater(first.index, last.index)
            self.assertGreater(last.index, fresh.index)
            self.assertEqual([first.mode, last.mode, fresh.mode], ["restore", "restore", "switch"])
            self.assertEqual(fresh.sources, dict(group="set", date="set", subject="reset"))
            for row in (first, last, fresh):
                self.assertEqual(row.example.question, first.example.question)
                self.assertNotIn(normalized(row.example.text), forbidden)

    def test_unavailable_state(self):
        h = History(last="count", topics=("count",))
        for selector in ("recent", "earliest", "group", "date", "subject", "previous"):
            self.assertIsNone(transition.locate(h, selector, "first"))
        self.assertIsNone(transition.locate(History(), "start", "day"))

    def test_refinement_cannot_revive_rejected_request(self):
        memory = History(last="count", topics=("count",))
        branch = Mock()
        action = dict(intent="schedule", slots=[])
        prior = dict(schema=1, version="test", actions=[action], question="first", confidence=0.0)
        branch.predict.return_value = dict(
            actions=[action],
            tracking=dict(group="keep", date="keep", subject="reset"),
            mode="refine",
            selector="current",
            index=0,
            question="first",
            confidence=0.97,
            question_confidence=0.99,
        )
        tokens = tokenize("забронируй столик после первой лекции")
        self.assertIs(transition.resolve(prior, branch, tokens, memory), prior)
        self.assertEqual(
            transition.resolve(dict(prior, confidence=0.8), branch, tokens, memory)["transition"], "refine"
        )

    def test_selector_is_trained_and_serialized(self):
        rows = encode(self.branch, self.train[:96])
        inputs, targets = next(batches(rows))
        params = self.branch.params
        grad = network.gradients(params, inputs, targets, None)
        self.assertGreater(float(abs(grad["track_selector"]).max()), 0.0001)
        data = {"transition." + name: v for name, v in params.items()}
        data["transition.vocab"] = json.dumps(self.branch.vocab)
        copy = transition.Transition(*read_weights(data, "transition."))
        self.assertEqual(measure(copy, rows), measure(self.branch, rows))
        data["transition.track_selector"] = data["transition.track_selector"][:, :-1]
        with self.assertRaises(ValueError):
            read_weights(data, "transition.")

    def test_unrelated_or_ambiguous_request_stays_with_original_handler(self):
        h = History(last="count", topics=("count",))
        branch = Mock()
        for intent, text, conflict in (
            ("schedule", "в среду или в пятницу", "ask_date"),
            ("schedule", "этот или предыдущий", ""),
            ("lesson_room", "поменять аудиторию", ""),
            ("change_group", "хочу изменить группу", ""),
            ("note", "запиши предмет", ""),
        ):
            prior = dict(actions=[dict(intent=intent, slots=[])], conflict=conflict)
            self.assertIs(transition.resolve(prior, branch, tokenize(text), h), prior)
        branch.predict.assert_not_called()
