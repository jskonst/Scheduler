import random
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import Mock

import numpy as np

from ai.dialogue import History
from ai.dialogue.switching import Switching, initialize, vocabulary
from ai.dialogue.switching.resolve import expand_title, preserve_question, resolve
from ai.evaluation.switching_dialogues import stats, unseen
from ai.model import features, network
from ai.runtime import Model
from ai.schema import decode, tokenize
from ai.training.corpus import annotate, normalized
from ai.training.dialogue.switching.data import build, samples
from ai.training.dialogue.switching.train import encode, measure


class SwitchingTest(unittest.TestCase):
    def setUp(self):
        self.h = History(
            last="count", topics=("count",), changes=(0,), subject_active=True, group_active=True
        )
        self.base = dict(
            schema=1, version="test", actions=[dict(intent="schedule", slots=[])], confidence=0.76
        )
        self.branch = Mock()

    def predict(self, template, mode, topic, fields, score=0.98):
        row = annotate("free schedule." + topic + " " + template)
        (action,) = decode(row.tokens, row.intents, row.tags)
        self.branch.predict.return_value = (mode, topic, fields, action, score)
        return resolve(self.base, self.branch, row.tokens, self.h)

    def test_explicit_intent_retains_planned_fields(self):
        state = dict(
            self.base,
            question="day",
            question_confidence=0.96,
            relation="follow",
            tracking={"subject": "keep", "group": "set"},
        )
        for question, phrase in [
            ("count", "сколько пар у этих ребят по нему"),
            ("first", "во сколько первая у них по тому же предмету"),
            ("last", "а заключительная по нему какая"),
        ]:
            fresh = dict(self.base, question=question, question_confidence=0.95)
            resolved = preserve_question(state, tokenize(phrase), self.h, lambda: fresh)
            self.assertEqual(resolved["question"], question)
            self.assertEqual(resolved["tracking"], state["tracking"])
            fresh["question_confidence"] = 0.57
            self.assertIs(preserve_question(state, tokenize(phrase), self.h, lambda: fresh), state)

    def test_ambiguous_intent_does_not_override_history(self):
        state = dict(self.base, question="day", relation="follow")
        for phrase in (
            "как в последнем запросе",
            "первая или последняя",
            "после первой пары",
            "верни последнюю группу",
            "а не первую",
            "сколько пар между первой и последней",
        ):
            self.assertIs(preserve_question(state, tokenize(phrase), self.h, self.branch), state)
        for attr in ("conflict", "review", "reference", "audit"):
            prior = dict(state, **{attr: "ask"})
            self.assertIs(preserve_question(prior, tokenize("какая последняя"), self.h, self.branch), prior)
        self.branch.assert_not_called()

    def test_isolation_and_noise(self):
        train, dev = build(3027, 40, 6)
        texts = {normalized(t.example.text) for c in train for t in c}
        self.assertTrue(texts.isdisjoint(normalized(t.example.text) for c in dev for t in c))
        self.assertTrue(texts.isdisjoint(normalized(t.example.text) for c in unseen() for t in c))
        rows = list(samples(train))
        variants = list(samples(train, random.Random(42)))
        self.assertEqual(len(train), 50)
        self.assertGreater(len(variants), len(rows))
        self.assertEqual({row.mode for row in variants}, {"change", "retain", "clear", "ask", "pass"})
        for r in variants:
            self.assertTrue(r.history.last)
            if r.mode == "retain":
                self.assertTrue(r.history.subject_active)
            if r.sources:
                self.assertEqual(
                    {k for k in ("group", "date", "subject") if r.sources[k] == "set"},
                    {s[2:] for s in r.example.tags if s.startswith("B-")},
                )
        vocab = vocabulary(variants)
        model = Switching(initialize(len(vocab), np.random.default_rng(42)), vocab)
        score = measure(model, encode(model, rows[:32]))
        self.assertEqual(sum(v for k, v in score.items() if k.endswith("_total")), 32)

    def test_change_multiple_fields(self):
        fields = dict(group="set", date="set", subject="keep")
        out = self.predict("в {date:среду} у {group:ТТ-36} последняя по нему когда", "retain", "last", fields)
        self.assertEqual((out["tracking"], out["question"]), (fields, "last"))
        self.assertEqual([s["name"] for s in out["actions"][0]["slots"]], ["date", "group"])
        fields = dict(group="keep", date="set", subject="set")
        out = self.predict("аналогично по {subject:теории чисел} в {date:четверг}", "change", "count", fields)
        self.assertEqual(out["tracking"], fields)
        fields = dict(group="keep", date="keep", subject="reset")
        out = self.predict("все занятия за день без фильтра", "clear", "day", fields)
        self.assertEqual(out["tracking"], fields)

    def test_ambiguity_and_missing_reference(self):
        fields = dict(group="keep", date="keep", subject="keep")
        text = "пары по геологии или по химии"
        out = self.predict(text, "ask", "day", fields)
        self.assertEqual(out["review"], "clarify")
        self.assertNotIn("tracking", out)
        self.assertIs(self.predict(text, "retain", "count", fields), self.base)
        self.h = replace(self.h, subject_active=False)
        self.assertIs(self.predict("сколько по этому предмету", "retain", "count", fields), self.base)

    def test_guards(self):
        for text in (
            "отмени первую по праву",
            "напомни про занятия по физике",
            "выгрузи всё по химии",
            "верни дату из предыдущего вопроса по физике",
            "сделай заметку по тому же предмету",
            "поставь в 12:00 по биологии",
        ):
            self.assertIs(resolve(self.base, self.branch, tokenize(text), self.h), self.base)
        self.branch.predict.assert_not_called()
        fields = dict(group="keep", date="keep", subject="set")
        for text in (
            "а по {subject:счёту} какая пара",
            "сколько по {subject:математике в} какое время",
            "покажи по {subject:физике} в среду",
            "а про {subject:окончание} лекций",
        ):
            self.assertIs(self.predict(text, "change", "count", fields), self.base)
        self.assertIs(self.predict("пары по {subject:физике}", "change", "day", fields, 0.5), self.base)

    def test_aside_does_not_change_topic(self):
        fields = dict(group="keep", date="set", subject="keep")
        out = self.predict("с тем же фильтром {date:завтра}, а то забыл расписание", "retain", "day", fields)
        self.assertIs(out, self.base)
        out = self.predict("расписание с тем же фильтром {date:завтра}", "retain", "day", fields)
        self.assertEqual(out["question"], "day")

    def test_restore_title_without_overwriting_other_fields(self):
        row = annotate("free schedule.count сколько по {subject:динамике систем} у {group:4/122}")
        (full,) = decode(row.tokens, row.intents, row.tags)
        subject, group = full["slots"]
        short = dict(full, slots=[dict(subject, start=row.tokens[3].start), group])
        prior = dict(
            self.base,
            question="count",
            actions=[short],
            tracking=dict(date="keep", subject="set", group="set"),
        )
        self.branch.predict.return_value = (full, "count", 0.97, 0.98)
        result = expand_title(prior, self.branch, row.tokens)
        self.assertEqual(result["actions"], [full])
        self.assertEqual(result["tracking"], prior["tracking"])
        self.branch.predict.return_value = (dict(full, slots=[subject]), "count", 0.97, 0.98)
        self.assertIs(expand_title(prior, self.branch, row.tokens), prior)

    def test_uncertain_change_requires_independent_agreement(self):
        row = annotate("free schedule.first у {group:ТГ-64} первая по {subject:истории искусства}")
        (action,) = decode(row.tokens, row.intents, row.tags)
        prior = dict(self.base, confidence=0.35)
        fields = dict(group="set", date="keep", subject="set")
        self.branch.predict.return_value = ("change", "first", fields, action, 0.65)
        opening = Mock()
        for answer in (
            (action, "day", 0.97, 0.99),
            (action, "first", 0.42, 0.95),
            (dict(action, slots=[]), "first", 0.99, 0.97),
        ):
            opening.predict.return_value = answer
            self.assertIs(resolve(prior, self.branch, row.tokens, self.h, opening), prior)
        opening.predict.return_value = (action, "first", 0.88, 0.97)
        out = resolve(prior, self.branch, row.tokens, self.h, opening)
        self.assertEqual(out["tracking"], fields)
        self.assertEqual(out["question"], "first")

    def test_roundtrip(self):
        row = annotate("free schedule.day занятия по {subject:геодезии}")
        rng = np.random.default_rng(13)
        vocab = vocabulary([])
        branch = Switching(initialize(len(vocab), rng), vocab)
        terms = features.vocabulary([row])
        base = network.initialize(len(terms), rng, questions=True)
        model = Model(base, terms, switching=branch)
        self.assertNotEqual(model.version, Model(base, terms).version)
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "model.npz"
            model.save(path)
            restored = Model.load(path)
            self.assertEqual(
                branch.predict(row.tokens, self.h), restored.switching.predict(row.tokens, self.h)
            )
            with np.load(path) as arrays:
                data = dict(arrays)
            data["switching.track_topic"][0, 0] += 1
            np.savez(path, **data)
            with self.assertRaises(ValueError):
                Model.load(path)
        branch.predict = Mock(side_effect=AssertionError)
        model.parse(row.text)
        model.parse(row.text, "lesson", self.h)
        model.parse(row.text, "setup", self.h)
        model.parse(row.text, history=replace(self.h, pending="date"))
        branch.predict.assert_not_called()

    def test_chains_measured_against_expected_state(self):
        turns = [
            dict(
                index=i,
                ok=ok,
                subject=ok,
                mode="change",
                state=dict(date=i, group=str(i), subject="a", topic="day"),
            )
            for i, ok in enumerate((True, False, False, True))
        ]
        result = stats([turns])
        self.assertEqual(result["longest"], 2)
        self.assertEqual(result["multi"], [1, 3])
        self.assertEqual(result["after_multi"], [1, 2])
        self.assertEqual(result["recovery"], [1, 2])
