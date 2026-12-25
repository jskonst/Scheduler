import json
import unittest
from unittest.mock import Mock

import numpy as np

from ai.dialogue import History, audit, tracking
from ai.dialogue.audit.resolve import resolve, trace
from ai.dialogue.origin import timeline_params
from ai.evaluation.dialogues import audit_score
from ai.model import network
from ai.model.checkpoint import read_weights
from ai.schema import tokenize
from ai.training.corpus import normalized
from ai.training.dialogue.audit.data import build, held_out, traces
from ai.training.dialogue.origin.train import paths
from ai.training.dialogue.tracking.train import batches, encode


class AuditTest(unittest.TestCase):
    def test_examples_and_trained_heads(self):
        rows, dev = build(178, 200, 80)
        texts = {normalized(r.example.text) for r in rows}
        self.assertTrue(texts.isdisjoint(normalized(r.example.text) for r in dev))
        self.assertTrue(texts.isdisjoint(held_out()))
        vocab = tracking.terms(rows)
        params = audit.initialize(len(vocab), np.random.default_rng(133))
        model = audit.Audit(params, vocab)
        x, y = next(batches(encode(model, rows)))
        grads = network.gradients(params, x, y, None)
        for key in ("track_subject", "track_date", "track_group", "question", "action", "slot"):
            self.assertGreater(float(abs(grads[key]).max()), 1e-6)
        x, y = next(paths(traces(845, 220)))
        grads = network.gradients(timeline_params(params), x, (y, np.zeros_like(y)), None)
        self.assertGreater(float(abs(grads["action"]).max()), 1e-5)
        store = {"audit." + k: v for k, v in params.items()}
        store["audit.vocab"] = json.dumps(vocab)
        copy = audit.Audit(*read_weights(store, "audit."))
        self.assertEqual(copy.trace((0, 0, 273), "group", True), model.trace((0, 0, 273), "group", True))

    def test_explicit_and_newer_values_win(self):
        net = Mock()
        net.trace.return_value = (3, 0.999)
        tracking = dict(group="keep", date="keep", subject="keep")
        turn = dict(question="last", tracking=tracking)

        def check(path):
            h = History(
                last="count",
                previous="first",
                topics=("count", "first", "day"),
                path=path,
                group_active=True,
                subject_active=True,
            )
            return trace(turn, h, net)

        self.assertEqual(check((0, 0, 273)), dict(field="group", source="hint", step=3))
        self.assertIsNone(check((0, 0, 17)))
        self.assertIsNone(check((0, 0, 273 | 546)))
        self.assertIsNone(check((0, 16, 273)))
        self.assertIsNone(check((1, 0, 273)))
        tracking["group"] = "set"
        self.assertIsNone(check((0, 0, 273)))
        tracking["group"] = "keep"
        net.trace.return_value = (3, 0.81)
        self.assertIsNone(check((0, 0, 273)))

    def test_no_override_of_profile_or_pending_turn(self):
        net = Mock()
        tokens = tokenize("перенеси мою пару по химии на понедельник")
        for intent in ("register", "change_group", "daily_on", "note", "lesson_room", "reminder", "schedule"):
            prior = dict(schema=1, actions=[dict(intent=intent, slots=[])])
            self.assertIs(resolve(prior, net, tokens, None), prior)
        self.assertIs(
            resolve(prior, net, tokenize("а когда у них первая"), History(last="count", pending="date")),
            prior,
        )
        net.predict.assert_not_called()

    def test_wrong_source_and_correct_answer_are_separate(self):
        row = dict(Tag="date.3", Match=True, Network={"audit": dict(field="date", source="hint", step=4)})
        self.assertEqual(audit_score([row], True)["corrected"], 1)
        self.assertEqual(audit_score([row], False)["false_interventions"], 1)
        row["Network"]["audit"]["step"] = 2
        self.assertEqual(audit_score([row], True)["corrected"], 0)

    def test_weak_recall_can_recover_subject_without_changing_date(self):
        memory = History(
            last="count",
            previous="day",
            topics=("count", "day"),
            path=(0, 1092),
            subject_active=True,
            other_day=True,
            group_active=True,
        )
        prior = dict(
            schema=1,
            version="a" * 64,
            question="count",
            relation="recall",
            reference=1,
            reliability=0.12,
            actions=[dict(intent="schedule", slots=[])],
        )
        tokens = tokenize("я про занятия по алгебре")
        tracker = Mock()
        tracker.vocab = {}
        slot = dict(name="subject", start=tokens[-1].start, end=tokens[-1].end)
        tracker.predict.return_value = dict(
            mode="request",
            question="count",
            question_confidence=0.99,
            confidence=0.99,
            tracking=dict(group="keep", date="keep", subject="set"),
            actions=[dict(intent="schedule", slots=[slot])],
        )
        out = resolve(prior, Mock(), tokens, memory, tracker)
        self.assertEqual(out["tracking"], dict(group="keep", date="keep", subject="set"))
        self.assertNotIn("reference", out)
        prior["reliability"] = 0.9
        self.assertIs(resolve(prior, Mock(), tokens, memory, tracker), prior)

    def test_moderate_confidence_needs_independent_agreement(self):
        history = History(
            last="day",
            previous="day",
            topics=("day", "day"),
            path=(0, 1092),
            subject_active=True,
            group_active=True,
        )
        fields = dict(group="keep", date="keep", subject="keep")
        action = dict(intent="schedule", slots=[])
        prior = dict(
            version="a" * 64,
            schema=1,
            actions=[action],
            question_confidence=0.99,
            question="count",
            tracking=fields,
            confidence=0.99,
            relation="follow",
        )
        net = Mock()
        net.predict.return_value = dict(
            question="count",
            confidence=0.8,
            question_confidence=0.99,
            mode="request",
            tracking=fields,
            actions=[action],
        )
        net.trace.return_value = (2, 0.99)
        tokens = tokenize("сколько занятий по нему")
        out = resolve(prior, net, tokens, history)
        self.assertEqual(out["audit"], dict(field="subject", step=2, source="hint"))
        prior["question"] = "day"
        self.assertIs(resolve(prior, net, tokens, history), prior)
