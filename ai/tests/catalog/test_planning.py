import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import Mock

import numpy as np

from ai.dialogue import History
from ai.dialogue.planning import SHAPES, Planner
from ai.dialogue.planning.candidates import ASK, DEFER, HOLD, TOPICS, Plan, options
from ai.dialogue.planning.resolve import resolve
from ai.evaluation.planning_blind import unseen as blind
from ai.evaluation.planning_dialogues import unseen
from ai.model import features, network
from ai.runtime import Model
from ai.schema import tokenize
from ai.training.corpus import annotate, normalized
from ai.training.dialogue.planning.data import batches, encode, splits
from ai.training.dialogue.planning.train import fit, step


class PlanningTest(unittest.TestCase):
    def setUp(self):
        self.h = History(
            last="count", topics=("count",), changes=(0,), group_active=True, subject_active=True
        )
        self.prior = dict(
            schema=1, version="test", actions=[dict(intent="schedule", slots=[])], confidence=0.95
        )
        self.text = "Ещё так же по теории чисел у 3/452 в четверг"
        self.tokens = tokenize(self.text)
        self.keys = tuple(t.key for t in self.tokens)
        self.goal = Plan("apply", "count", 7, 9, (4, 6))

    def test_joint_alternatives(self):
        plans, x = options(self.keys, self.h)
        for plan in (
            ASK,
            DEFER,
            self.goal,
            replace(self.goal, subject=(4, 5)),
            replace(self.goal, subject=HOLD),
            replace(self.goal, topic="day", subject=None),
            replace(self.goal, group=None, date=None),
        ):
            self.assertIn(plan, plans)
        self.assertEqual(len(plans), len(set(plans)))
        self.assertEqual(x.shape, (len(plans), SHAPES["input"][0]))
        self.assertFalse(any(p.subject == HOLD for p in options(self.keys, History())[0]))

    def test_listwise_training_with_identical_text(self):
        rows = []
        for kind in TOPICS:
            h = replace(self.h, last=kind, topics=(kind,))
            plans, x = options(self.keys, h)
            rows.append((x, plans.index(replace(self.goal, topic=kind))))
        other, features_ = options(("не", "помню", "предмет"), self.h)
        rows.append((features_, other.index(ASK)))
        model, scores = fit(rows, rows, 310, 18)
        self.assertEqual(max(scores), len(rows))
        self.assertEqual(step(model, next(batches(rows))), len(rows))
        for kind in TOPICS:
            h = replace(self.h, last=kind, topics=(kind,))
            plan, _, _ = model.choose(self.keys, h)
            self.assertEqual(plan, replace(self.goal, topic=kind))

    def test_joint_commit_or_defer(self):
        planner = Mock()
        planner.choose.return_value = (self.goal, 0.95, 0.92)
        result = resolve(self.prior, planner, self.tokens, self.h)
        self.assertEqual(result["tracking"], dict(group="set", date="set", subject="set"))
        slots = {s["name"]: self.text[s["start"] : s["end"]] for s in result["actions"][0]["slots"]}
        self.assertEqual(slots, dict(subject="теории чисел", date="четверг", group="3/452"))
        for plan, score, gap in (
            (DEFER, 0.99, 0.98),
            (self.goal, 0.52, 0.1),
            (self.goal, 0.77, 0.57),
            (replace(self.goal, group=None), 0.99, 0.98),
            (replace(self.goal, date=None), 0.99, 0.98),
        ):
            planner.choose.return_value = (plan, score, gap)
            self.assertIs(resolve(self.prior, planner, self.tokens, self.h), self.prior)

    def test_exclusions(self):
        planner = Mock()
        for text in (
            "В среду и четверг по физике",
            "для 4/222 и 2/226 по матану",
            "Поставь напоминание по ней",
            "Вместо неё историю",
            "Отмени пару по химии",
            "А 27.01 по той же дисциплине?",
            "Сколько по ней в 10:20?",
            "Аудитория по физике",
            "А что у меня по истории?",
            "А для меня по этому предмету?",
        ):
            self.assertIs(resolve(self.prior, planner, tokenize(text), self.h), self.prior)
        pending = replace(self.h, pending="date")
        self.assertIs(resolve(self.prior, planner, self.tokens, pending), self.prior)
        write = dict(self.prior, actions=[dict(intent="change_group", slots=[])])
        self.assertIs(resolve(write, planner, self.tokens, self.h), write)
        planner.choose.assert_not_called()
        planner.choose.return_value = (ASK, 0.96, 0.93)
        review = resolve(self.prior, planner, tokenize("По алгебре или по физике?"), self.h)
        self.assertEqual(review["review"], "clarify")
        self.assertNotIn("tracking", review)

    def test_interest_is_not_a_group_change(self):
        for text in (
            "В среду по математике меня интересует то же самое",
            "То же самое по математике в среду",
        ):
            planner = Mock()
            tokens = tokenize(text)
            keys = [t.key for t in tokens]
            start = keys.index("математике")
            planner.choose.return_value = (
                Plan("apply", "count", None, keys.index("среду"), (start, start + 1)),
                0.96,
                0.93,
            )
            prior = dict(self.prior, conflict="check_date")
            result = resolve(prior, planner, tokens, self.h)
            self.assertEqual(result["tracking"], dict(group="keep", date="set", subject="set"))
            self.assertNotIn("conflict", result)

    def test_split_and_counterfactuals(self):
        train, dev = splits(310, 20, 6)
        self.assertEqual(len(encode(train)), len(train))
        self.assertEqual(len(encode(dev)), len(dev))
        texts = {normalized(e.text) for e, _, _ in train}
        self.assertTrue(texts.isdisjoint(normalized(e.text) for e, _, _ in dev))
        chains = list(unseen())
        self.assertTrue(texts.isdisjoint(normalized(t.example.text) for c in chains for t in c))
        self.assertEqual(len({c[1].example.text for c in chains[:4]}), 1)
        self.assertEqual({c[1].expected.topic for c in chains[:4]}, set(TOPICS))
        self.assertGreater(len(train), len(texts))

    def test_independent_dialogues(self):
        chains = list(blind())
        self.assertEqual([len(c) for c in chains], [10] * 10)
        texts = {normalized(t.example.text) for c in chains for t in c}
        self.assertEqual(len(texts), 100)
        self.assertTrue(texts.isdisjoint(normalized(t.example.text) for c in unseen() for t in c))
        for chain in chains:
            for i, t in enumerate(chain):
                self.assertIn(t.expected.topic, TOPICS)
                if t.mode == "ask":
                    self.assertEqual(t.expected, chain[i - 1].expected)

    def test_artifact_validation(self):
        row = annotate("free schedule.day занятия по {subject:геодезии}")
        vocab = features.vocabulary([row])
        base = network.initialize(len(vocab), np.random.default_rng(42), questions=True)
        params = {name: np.zeros(shape, dtype=np.float32) for name, shape in SHAPES.items()}
        for invalid in (
            dict(params, bias=np.ones(1)),
            dict(params, extra=params["bias"]),
            dict(params, score=params["score"] + np.nan),
        ):
            with self.assertRaises(ValueError):
                Planner(invalid)
        model = Model(base, vocab, planner=Planner(params))
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "model.npz"
            legacy = Model(base, vocab)
            legacy.save(Path(root) / "old.npz")
            self.assertIsNone(Model.load(Path(root) / "old.npz").planner)
            self.assertNotEqual(legacy.version, model.version)
            model.save(path)
            restored = Model.load(path)
            self.assertEqual(restored.version, model.version)
            self.assertEqual(restored.planner.choose(self.keys, self.h)[2], 0.0)
            with np.load(path) as arrays:
                data = dict(arrays)
            data["planner.input"][2, 1] += 1
            np.savez(path, **data)
            with self.assertRaises(ValueError):
                Model.load(path)
