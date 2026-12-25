import json
import unittest
from unittest.mock import Mock

import numpy as np

from ai.dialogue import History, origin, tracking
from ai.dialogue.origin.resolve import available, resolve
from ai.evaluation.dialogues import origin_score
from ai.model import network
from ai.model.checkpoint import read_weights
from ai.schema import tokenize
from ai.server import parse_request
from ai.training.corpus import normalized
from ai.training.dialogue.origin.data import build, held_out, timeline
from ai.training.dialogue.origin.train import encode, paths
from ai.training.dialogue.tracking.train import batches


class OriginTest(unittest.TestCase):
    def test_isolated_training_and_serialization(self):
        rows, dev = build(91, 150, 100)
        train = {normalized(r.example.text) for r in rows}
        self.assertTrue(train.isdisjoint(normalized(r.example.text) for r in dev))
        self.assertTrue(train.isdisjoint(held_out()))
        vocab = tracking.terms(rows)
        rng = np.random.default_rng(202)
        params = origin.initialize(len(vocab), rng)
        branch = origin.Origin(params, vocab)
        x, y = next(batches(encode(branch, rows)))
        grads = network.gradients(params, x, y, None)
        for key in ("track_field", "action", "slot"):
            self.assertGreater(float(abs(grads[key]).max()), 1e-5)
        x, y = next(paths(timeline(228, 90)))
        mem = origin.timeline_params(params)
        grads = network.gradients(mem, x, (y, np.zeros_like(y)), None)
        self.assertGreater(float(abs(grads["action"]).max()), 1e-5)
        store = {"origin." + k: v for k, v in params.items()}
        store["origin.vocab"] = json.dumps(vocab)
        copy = origin.Origin(*read_weights(store, "origin."))
        self.assertEqual(
            copy.trace((0, 0, 273), "group", "locate"), branch.trace((0, 0, 273), "group", "locate")
        )

    def test_server_rejects_bad_history(self):
        model = Mock()
        for sequence in ([0], [1, -1], [True, 1], [4096, 0], ["2", 0], "bad"):
            with self.assertRaises(ValueError):
                parse_request(
                    model,
                    dict(
                        text="проверь день",
                        history=dict(
                            last="count", previous="first", topics=["count", "first"], path=sequence
                        ),
                    ),
                )
        model.parse.assert_not_called()

    def test_boundaries_and_action_isolation(self):
        h = History(last="count", previous="first", topics=("count", "first", "day"), path=(128, 128, 273))
        self.assertTrue(available(h, "group", 3, "hint"))
        self.assertFalse(available(h, "group", 2, "hint"))
        for mask in (1, 16, 272):
            changed = History(last=h.last, previous=h.previous, topics=h.topics, path=(mask, 128, 273))
            self.assertFalse(available(changed, "group", 3, "hint"))
        locator = Mock()
        query = tokenize("ты тогда перепутал группу")
        result = dict(schema=1, version="a" * 64, actions=[dict(intent="schedule", slots=[])])
        for intent in ("change_group", "register", "daily_on", "note", "lesson_room", "reminder"):
            prior = dict(result, actions=[dict(intent=intent, slots=[])])
            self.assertIsNone(resolve(prior, locator, query, h))
        for text in (
            "исправь тогда настройки группы",
            "ты тогда перепутал аудиторию",
            "ты перепутал основную группу",
        ):
            self.assertIsNone(resolve(result, locator, tokenize(text), h))
        locator.predict.assert_not_called()
        locator.predict.return_value = ("locate", "group", 0.99, [])
        locator.trace.return_value = (3, "hint", 0.99)
        fix = resolve(result, locator, query, h)
        self.assertEqual(fix["origin"], dict(field="group", step=3, source="hint"))
        locator.trace.return_value = (2, "hint", 0.99)
        self.assertEqual(resolve(result, locator, query, h)["review"], "clarify")

    def test_follow_up_vs_return_after_repair(self):
        memory = History(
            last="last",
            previous="first",
            topics=("last", "first"),
            group_active=True,
            changes=(0, 1),
            path=(17, 16),
        )
        prior = dict(
            schema=1,
            version="a" * 64,
            actions=[dict(intent="schedule", slots=[])],
            question="first",
            question_confidence=0.99,
            reliability=0.14,
            relation="recall",
            reference=2,
        )
        locator = Mock()
        text = tokenize("когда им на первую")
        res = resolve(prior, locator, text, memory)
        self.assertEqual(res["relation"], "follow")
        self.assertNotIn("reference", res)
        self.assertIsNone(resolve(prior, locator, tokenize("напомни про первую у них"), memory))
        self.assertIsNone(resolve(dict(prior, reliability=0.88), locator, text, memory))
        locator.predict.assert_not_called()

    def test_explicit_correction_is_read_only(self):
        memory = History(
            last="day",
            previous="first",
            topics=("day", "first"),
            group_active=True,
            changes=(0, 0),
            path=(128, 16),
        )
        text = tokenize("я раньше ошибся с группой, нужна 7/326")
        slot = dict(name="group", start=text[-1].start, end=text[-1].end)
        prior = dict(
            schema=1, version="a" * 64, confidence=0.81, actions=[dict(intent="change_group", slots=[slot])]
        )
        locator = Mock()
        locator.predict.return_value = ("replace", "group", 0.99, [(text[-1], "B-group", 0.99)])
        locator.trace.return_value = (2, "explicit", 0.99)
        res = resolve(prior, locator, text, memory)
        self.assertEqual([a["intent"] for a in res["actions"]], ["schedule"])
        self.assertIsNone(resolve(dict(prior, confidence=0.99), locator, text, memory))
        self.assertIsNone(
            resolve(prior, locator, tokenize("я раньше ошибся с группой, смени на 7/326"), memory)
        )
        slot["start"] += 1
        self.assertIsNone(resolve(prior, locator, text, memory))

    def test_correct_answer_alone_is_not_a_correct_trace(self):
        row = dict(Tag="group.hint.4", Match=True, Network={})
        self.assertEqual(origin_score([row])["located"], 0)
        row["Network"] = dict(origin=dict(field="group", step=5, source="hint"))
        self.assertEqual(origin_score([row]), dict(total=1, located=1, corrected=1))
