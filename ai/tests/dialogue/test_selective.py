import json
import unittest
from unittest.mock import Mock

import numpy as np

from ai.dialogue import History, selective, tracking
from ai.evaluation.dialogues import recovery_steps
from ai.model import network
from ai.model.checkpoint import read_weights
from ai.schema import tokenize
from ai.training.corpus import normalized
from ai.training.dialogue.history.rollout import held_out
from ai.training.dialogue.isolation.train import triples
from ai.training.dialogue.ranking.data import Frame
from ai.training.dialogue.selective.data import build, change
from ai.training.dialogue.selective.train import encode
from ai.training.dialogue.tracking.train import batches


class SelectiveTest(unittest.TestCase):
    def test_isolated_dialogues(self):
        rows, dev, stats = build(772, 36, 12)
        words = {normalized(r.example.text) for r in rows}
        self.assertEqual(len(rows), 360)
        self.assertEqual(stats["injected"], 72)
        self.assertTrue(words.isdisjoint(held_out()))
        self.assertTrue(words.isdisjoint(normalized(r.example.text) for r in dev))
        for i in range(0, len(rows), 5):
            self.assertEqual(rows[i].mode, "edit")
            self.assertEqual(rows[i + 1].mode, "edit")
            self.assertEqual(rows[i + 1].history.previous, rows[i].history.last)

    def test_triples_keep_complementary_fields(self):
        rows = triples(72, 50, held_out())
        for a, b, both in zip(*[iter(rows)] * 3, strict=True):
            self.assertEqual(a.history, b.history)
            self.assertEqual(a.history, both.history)
            changed = [{k for k, v in r.sources.items() if v == "back"} for r in (a, b, both)]
            self.assertEqual([len(s) for s in changed], [1, 1, 2])
            self.assertEqual(changed[0] | changed[1], changed[2])

    def test_field_sources(self):
        frames = [
            Frame("count", ("1/203", "среда", "алгебра")),
            Frame("count", ("1/204", "среда", "алгебра")),
            Frame("first", ("1/204", "вторник", "")),
            Frame("last", ("1/206", "среда", "физика")),
        ]
        self.assertEqual(change(frames, "group", "back"), "1/204")
        self.assertEqual(change(frames, "date", "back"), "вторник")
        self.assertEqual(change(frames, "topic", "back"), "first")
        self.assertEqual(change(frames, "subject", "back"), "физика")
        self.assertEqual(change(frames, "group", "initial"), "1/206")
        self.assertIsNone(change(frames[:2], "date", "back"))

    def test_heads_receive_gradients_and_round_trip(self):
        rows = triples(551, 42, set())
        vocab = tracking.terms(rows)
        model = selective.Selective(selective.initialize(len(vocab), np.random.default_rng(42)), vocab)
        inputs, targets = next(batches(encode(model, rows)))
        grads = network.gradients(model.params, inputs, targets, None)
        for name in selective.HEADS:
            self.assertGreater(float(abs(grads[name]).max()), 1e-5)
        store = {"selective." + k: v for k, v in model.params.items()}
        store["selective.vocab"] = json.dumps(vocab)
        copy = selective.Selective(*read_weights(store, "selective."))
        self.assertEqual(
            copy.predict(rows[0].tokens, rows[0].history), model.predict(rows[0].tokens, rows[0].history)
        )
        store["selective.track_topic"] = store["selective.track_topic"][:, :-1]
        with self.assertRaises(ValueError):
            read_weights(store, "selective.")

    def test_dispatch_guards(self):
        model = Mock()
        prior = dict(schema=1, version="test", actions=[dict(intent="schedule", slots=[])])
        history = History(last="count", topics=("count",))
        for text in (
            "верни аудиторию",
            "верни дату или предмет",
            "верни подписку на группу",
            "включи уведомления как раньше",
            "верни дату задания",
        ):
            self.assertIs(selective.resolve(prior, model, tokenize(text), history), prior)
        for other in (None, History(last="count", topics=("count",), pending="date")):
            self.assertIs(selective.resolve(prior, model, tokenize("верни дату"), other), prior)
        model.predict.assert_not_called()

    def test_explicit_keep_blocks_unwanted_rollback(self):
        memory = History(last="count", previous="first", topics=("count", "first"), changes=(0, 7))
        item = dict(intent="schedule", slots=[])
        prior = dict(schema=1, version="test", actions=[item])
        for keep, undo, phrase in (
            ("date", "group", "число то же, верни предыдущую группу"),
            ("group", "date", "номер не меняем, верни прошлую дату"),
            ("subject", "date", "оставь дисциплину и откати день"),
            ("date", "subject", "предмет восстанови, не трогай дату"),
        ):
            branch = Mock()
            fields = dict.fromkeys(tracking.FIELDS, "keep")
            fields[keep] = fields[undo] = "back"
            branch.predict.return_value = dict(
                mode="edit", source="keep", confidence=0.97, question="count", actions=[item], tracking=fields
            )
            result = selective.resolve(prior, branch, tokenize(phrase), memory)
            self.assertEqual(result["tracking"][keep], "keep")
            self.assertEqual(result["tracking"][undo], "back")

    def test_low_confidence_anchor_is_not_promoted(self):
        memory = History(last="count", previous="first", topics=("count", "first"), changes=(0, 7))
        item = dict(intent="schedule", slots=[dict(name="date", start=15, end=20)])
        prior = dict(schema=1, version="test", actions=[item])
        branch = Mock()
        branch.predict.return_value = dict(
            mode="edit",
            source="keep",
            confidence=0.62,
            question="count",
            actions=[item],
            tracking=dict(group="keep", date="back", subject="keep"),
        )
        self.assertIs(selective.resolve(prior, branch, tokenize("верни день до среды"), memory), prior)

    def test_recovery_rejects_nonidentical_injections(self):
        rows = [
            dict(Case="1", Text=str(i), Want={}, Before={"Group": "2/432"}, Tag=tag, Match=True)
            for i, tag in enumerate(["group", "follow", "follow"])
        ]
        self.assertEqual(len(recovery_steps(rows, rows)), 3)
        with self.assertRaises(ValueError):
            recovery_steps(rows, [dict(rows[0], Before={}), *rows[1:]])
        with self.assertRaises(ValueError):
            recovery_steps(rows[:2], rows[:2])
