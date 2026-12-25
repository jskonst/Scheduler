import json
import unittest
from unittest.mock import Mock

import numpy as np

from ai.dialogue import History, review, tracking
from ai.dialogue.review import Plan
from ai.dialogue.review.resolve import recheck_date, resolve
from ai.model import network
from ai.model.checkpoint import read_weights
from ai.schema import tokenize
from ai.training.corpus import normalized
from ai.training.dialogue.review.data import build, held_out
from ai.training.dialogue.review.train import comparisons, encode, target, train_verdict
from ai.training.dialogue.tracking.train import batches


class ReviewTest(unittest.TestCase):
    def setUp(self):
        self.history = History(
            last="first", previous="first", topics=("first", "first", "count"), changes=(0, 2, 1)
        )
        self.base = dict(
            schema=1,
            version="1" * 64,
            actions=[dict(intent="schedule", slots=[])],
            confidence=0.99,
            question_confidence=0.99,
            question="first",
            relation="carry",
            tracking=dict(group="back", date="back", subject="back"),
        )

    def test_isolation_gradients_and_verdict_training(self):
        train, calibration, dev, stats = build(235, 88, 44, 44)
        self.assertEqual(stats["edit"], 60)
        excluded = held_out()
        for rows in (dev, calibration, train):
            texts = {normalized(row.example.text) for row in rows}
            self.assertTrue(excluded.isdisjoint(texts))
            excluded.update(texts)
        rng = np.random.default_rng(42)
        vocab = tracking.terms(train)
        params = review.initialize(len(vocab), rng)
        branch = review.Review(params, vocab)
        x, y = next(batches(encode(branch, train)))
        grads = network.gradients(params, x, y, None)
        for name in review.HEADS:
            self.assertGreater(float(abs(grads[name]).max()), 1e-5)
        model = Mock()
        model.parse.return_value = self.base
        checks = comparisons(model, branch, calibration, 42, len(calibration))
        self.assertEqual(model.parse.call_count, len(calibration))
        self.assertEqual(sum(checks[2]), len(calibration))
        self.assertEqual(set(checks[1]), set(range(len(review.VERDICTS))))
        before = params["verdict"].copy()
        train_verdict(params, checks, rng, epochs=2)
        self.assertFalse(np.array_equal(before, params["verdict"]))
        store = {"review." + k: v for k, v in params.items()}
        store["review.vocab"] = json.dumps(vocab)
        copy = review.Review(*read_weights(store, "review."))
        args = self.base, tokenize("верни номер группы и дату"), self.history
        self.assertEqual(branch.predict(*args), copy.predict(*args))

    def test_revise_does_not_restore_an_unrequested_subject(self):
        text = tokenize("верни отдельно номер группы и день")
        both = Plan("edit", ("back", "back", "keep", "keep"))
        model = Mock()
        model.predict.return_value = both, 0.98, "revise", 0.99
        out = resolve(self.base, model, text, self.history)
        self.assertEqual(out["tracking"], dict(group="back", date="back", subject="keep"))
        self.assertEqual(self.base["tracking"]["subject"], "back")
        self.assertEqual(out["review"], "revise")
        model.predict.return_value = both, 0.98, "accept", 0.99
        self.assertEqual(resolve(out, model, text, self.history)["review"], "accept")
        missing = History(last="first", topics=("first",), changes=(0,))
        self.assertEqual(target(both, both, missing), "clarify")
        model.predict.return_value = both, 0.98, "clarify", 0.98
        self.assertEqual(resolve(self.base, model, text, missing)["review"], "clarify")

    def test_protects_coordinated_fields(self):
        model = Mock()
        model.predict.return_value = Plan("edit", ("keep", "back", "keep", "back")), 0.99, "revise", 0.99
        for text in (
            "верни смысл запроса, оставь день и группу",
            "дату и группу сохрани а тип вопроса верни",
        ):
            prior = dict(self.base, tracking=dict.fromkeys(tracking.FIELDS, "keep"))
            self.assertIs(resolve(prior, model, tokenize(text), self.history), prior)
            self.assertEqual(resolve(self.base, model, tokenize(text), self.history)["review"], "clarify")
        result = resolve(self.base, model, tokenize("откатить день или предмет"), self.history)
        self.assertEqual(result["review"], "clarify")
        self.assertNotIn("tracking", result)

    def test_skips_writes_and_explicit_values(self):
        model = Mock()
        for action in (
            dict(intent="lesson_room", slots=[]),
            dict(intent="daily_on", slots=[]),
            dict(intent="schedule", slots=[dict(name="date")]),
        ):
            prior = dict(self.base, actions=[action])
            self.assertIs(resolve(prior, model, tokenize("откати дату"), self.history), prior)
        for text in ("верни номер аудитории", "верни дату на завтра", "верни предмет на 20.02"):
            self.assertIs(resolve(self.base, model, tokenize(text), self.history), self.base)
        model.predict.assert_not_called()

    def test_keeps_distinct_sources_and_respects_exclusions(self):
        model = Mock()
        mixed = dict(self.base, tracking=dict(group="initial", date="back", subject="keep"))
        model.predict.return_value = (
            Plan("edit", ("initial", "initial", "keep", "keep")),
            0.95,
            "revise",
            0.99,
        )
        text = tokenize("верни исходную группу и предыдущий день")
        self.assertIs(resolve(mixed, model, text, self.history), mixed)
        prior = dict(mixed, tracking=dict(group="back", date="back", subject="keep"))
        model.predict.return_value = Plan("edit", ("back", "back", "keep", "keep")), 0.96, "accept", 0.99
        result = resolve(prior, model, tokenize("предыдущая группа без изменения дня"), self.history)
        self.assertEqual(result["tracking"], dict(group="back", date="keep", subject="keep"))
        self.assertEqual(result["review"], "revise")
        text = tokenize("верни предыдущий день но день всё же не меняй")
        self.assertEqual(resolve(prior, model, text, self.history)["review"], "clarify")

    def test_fragments_require_strong_read_only_evidence(self):
        model = Mock()
        text = tokenize("верни группу и тип запроса")
        fragments = [dict(intent="unknown", slots=[]), dict(intent="schedule", slots=[])]
        prior = dict(schema=1, version="1" * 64, confidence=0.5, actions=fragments)
        plan = Plan("edit", ("back", "keep", "keep", "back"))
        model.predict.return_value = plan, 0.8, "revise", 0.99
        self.assertIs(resolve(prior, model, text, self.history), prior)
        model.predict.return_value = plan, 0.99, "revise", 0.99
        result = resolve(prior, model, text, self.history)
        self.assertEqual(result["topic_reference"], 3)
        self.assertEqual([a["intent"] for a in result["actions"]], ["schedule"])
        for action in (dict(intent="note", slots=[dict(name="note")]), dict(intent="daily_off", slots=[])):
            original = dict(prior, actions=[fragments[0], action])
            self.assertIs(resolve(original, model, text, self.history), original)

    def test_restore_entire_break_request(self):
        model = Mock()
        model.predict.return_value = Plan("previous"), 0.99, "revise", 0.99
        history = History(last="count", previous="gaps", topics=("count", "gaps", "day"))
        result = resolve(self.base, model, tokenize("повтори прошлое сообщение целиком"), history)
        self.assertEqual(result["reference"], 2)
        self.assertEqual(result["question"], "gaps")
        self.assertEqual(result["tracking"]["subject"], "reset")

    def test_one_step_checks_that_the_named_value_actually_changes(self):
        prior = dict(self.base, tracking=dict.fromkeys(tracking.FIELDS, "keep"), reference=2)
        model = Mock()
        model.predict.side_effect = [
            (Plan("pass"), 0.65, "pass", 0.7),
            (Plan("edit", ("back", "keep", "keep", "keep")), 0.99, "revise", 0.99),
        ]
        text = tokenize("номер группы на один шаг назад")
        result = resolve(prior, model, text, self.history)
        self.assertEqual(result["tracking"]["group"], "back")
        self.assertNotIn("reference", result)
        self.assertEqual(result["actions"][0]["end"], text[-1].end)
        self.assertEqual([t.key for t in model.predict.call_args.args[1]], ["номер", "группы", "назад"])

    def test_recheck_only_accepts_a_clear_date_and_subject(self):
        memory = History(last="count", topics=("count",), subject_active=True, evidence="other_date")
        prior = dict(
            schema=1,
            version="1" * 64,
            question="count",
            conflict="ask_date",
            reliability=0.1,
            actions=[dict(intent="schedule", slots=[])],
        )
        text = tokenize("а в среду сколько по истории")
        candidate = dict(
            self.base,
            question="count",
            relation="follow",
            tracking=dict(group="keep", date="set", subject="set"),
            actions=[dict(intent="schedule", slots=[dict(name="date"), dict(name="subject")])],
        )
        propose = Mock(return_value=candidate)
        out = recheck_date(prior, text, memory, propose)
        self.assertEqual(out["review"], "recheck")
        self.assertEqual(propose.call_args.args[2].evidence, "")
        self.assertEqual(memory.evidence, "other_date")
        for variant in ("не в среду сколько по истории", "в среду или в пятницу сколько по истории"):
            self.assertIs(recheck_date(prior, tokenize(variant), memory, propose), prior)
        propose.assert_called_once()
        for override in (
            dict(question="last"),
            dict(confidence=0.8),
            dict(actions=[dict(intent="note", slots=[])]),
        ):
            propose.return_value = {**candidate, **override}
            self.assertIs(recheck_date(prior, text, memory, propose), prior)
