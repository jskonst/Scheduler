import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

import numpy as np

from ai.dialogue import History, opening, resume
from ai.evaluation.compare import calibration_metrics
from ai.model import features, network, reliability
from ai.runtime import Model
from ai.schema import decode, tokenize
from ai.training.calibration import fit_retention
from ai.training.corpus import annotate
from ai.training.refine import fit


class RetentionTest(unittest.TestCase):
    def test_reference_disagreement_or_missing_label_keeps_original_gradient(self):
        delta = np.zeros((3, 2), dtype=np.float32)
        old = np.array([[0.9, 0.1], [0.2, 0.8], [0.5, 0.5]])
        network.retain_distribution(delta, np.array([0, 0, -1]), old, 0.4)
        np.testing.assert_allclose(delta, [[0.04, -0.04], [0, 0], [0, 0]], atol=1e-7)

    def test_transfer_and_save(self):
        examples = [
            annotate("free schedule.first первая пара группы {group:АУ-74}"),
            annotate("free unknown не выключай ничего"),
        ]
        rng = np.random.default_rng(349)
        vocab = features.vocabulary(examples[:1])
        old = Model(network.initialize(len(vocab), rng, questions=True), vocab)
        before = old.params["embedding"].copy()
        core, _, _ = fit(old, examples * 2, examples, 31, 1, 2, 0.001, retention=0.4)
        np.testing.assert_array_equal(old.params["embedding"], before)
        vocab = opening.vocabulary(examples)
        branch = opening.Opening(opening.initialize(len(vocab), rng), vocab)
        weights, _ = fit_retention(core, examples)
        model = Model(core.params, core.vocab, resumer=branch, calibration_weights=weights)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "model.npz"
            model.save(path)
            restored = Model.load(path)
            self.assertEqual(restored.version, model.version)
            self.assertNotEqual(restored.version, core.version)
            np.testing.assert_array_equal(weights, restored.calibration_weights)
            self.assertEqual(restored.resumer.predict(examples[0].tokens), branch.predict(examples[0].tokens))

    def test_calibration_keeps_abstentions_and_never_promotes_writes(self):
        weights = np.array([0.3, 1.8], dtype=np.float32)
        self.assertEqual(reliability.probability(0.0, weights), 0.0)
        scores = [reliability.probability(p, weights) for p in (0.0, 0.1, 0.3, 0.7, 0.99, 1.0)]
        self.assertEqual(scores, sorted(scores))
        result = dict(confidence=0.5, actions=[dict(intent="schedule"), dict(intent="daily_on")])
        self.assertEqual(reliability.apply(result, weights), result)
        for invalid in ([0.0, 1.0], [1.0, 0.0, 2.0], [np.nan, 0.0]):
            with self.assertRaises(ValueError):
                reliability.validate(np.array(invalid, dtype=np.float32))

    def test_question_and_slot_errors_calibrate_against_exact_result(self):
        actions = [dict(intent="schedule")]
        rows = [
            dict(expected=actions, candidate=dict(actions=actions, confidence=0.8)),
            dict(
                expected=actions,
                question="count",
                candidate=dict(actions=actions, confidence=1.0, question="day", question_confidence=0.95),
            ),
        ]
        metrics = calibration_metrics(rows, "candidate")
        self.assertAlmostEqual(metrics["brier"], (0.2**2 + 0.95**2) / 2)
        self.assertAlmostEqual(metrics["ece"], (0.2 + 0.95) / 2)
        self.assertEqual(metrics["errors_at_90"], 1)

    def test_frozen_parser_cannot_introduce_a_write(self):
        tokens = tokenize("повторить предыдущий запрос")
        read = dict(actions=[dict(intent="schedule")], confidence=0.55)
        write = dict(actions=[dict(intent="note")], confidence=0.99)
        self.assertIs(reliability.reconcile(read, write, tokens), read)
        self.assertIs(reliability.reconcile(write, read, tokens), write)

    def test_return_without_subject_needs_one_group_and_one_date(self):
        history = History(last="count", topics=("count",))
        result = dict(schema=1, version="demo", confidence=0.0, actions=[dict(intent="schedule", slots=[])])
        model = Mock()

        def run(template):
            row = annotate("free schedule.first " + template)
            action = decode(row.tokens, row.intents, row.tags)[0]
            model.predict.return_value = (action, "first", 0.97, 0.98)
            return resume.resolve(result, model, row.tokens, history)

        request = "Снова к {group:Т-42}. Первая пара {date:в четверг}?"
        resolved = run(request)
        self.assertEqual(resolved["question"], "first")
        self.assertEqual(resolved["relation"], "new")
        self.assertIs(run(request + " Или в пятницу?"), result)
        self.assertIs(run(request.replace("Первая", "По этому предмету первая")), result)
        self.assertIs(run(request.replace("Снова", "Снова от А-44")), result)
        self.assertIs(run(request.replace("Снова", "Снова завтра")), result)

    def test_specific_recall_requires_unique_history_and_no_other_instructions(self):
        base = dict(schema=1, version="demo", actions=[dict(intent="schedule")])
        history = History(last="day", previous="first", topics=("day", "first", "last"))
        model = Mock()

        def run(text, h=history, result=base):
            tokens = tokenize(text)
            action = decode(tokens, ["schedule"] * len(tokens), ["O"] * len(tokens))[0]
            model.predict.return_value = (action, "last", 0.94, 0.98)
            return resume.resolve(result, model, tokens, h)

        text = "Вспомни наш разговор о конце занятий"
        self.assertEqual(run(text)["reference"], 3)
        self.assertEqual(run(text)["relation"], "recall")
        for phrase in (
            "Вернись к последнему вопросу",
            text + " или о первой паре",
            text + " в пятницу",
            text + " у МП-22",
            text + " и отключи подписку",
        ):
            self.assertIs(run(phrase), base)
        self.assertIs(
            run(text, History(last="day", previous="last", topics=("day", "last", "first", "last"))), base
        )
        change = dict(base, actions=[dict(intent="change_group")])
        self.assertIs(run(text, result=change), change)
