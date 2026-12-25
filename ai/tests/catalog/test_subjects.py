import random
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

import numpy as np

from ai.dialogue import History
from ai.dialogue.replay import Replay, initialize
from ai.dialogue.subjects.resolve import resolve, supported_subject
from ai.evaluation.subject_dialogues import metrics
from ai.schema import tokenize
from ai.training.corpus import normalized
from ai.training.dialogue.replay.train import encode
from ai.training.dialogue.subjects import data
from ai.training.dialogue.subjects.train import measure, transfer, unseen_features


class SubjectTest(unittest.TestCase):
    def test_long_dialogues_and_isolation(self):
        train, dev = data.build(97, 40, 6)
        held = data.held_out()
        held.update(normalized(t.example.text) for c in dev for t in c)
        self.assertFalse(set(data.TRAIN) & set(data.VALID))
        for chain in train:
            self.assertGreater(len(chain), 12)
            self.assertEqual(chain[0].mode, "change")
            self.assertEqual(chain[-1].mode, "pass")
            for t, r in zip(chain, data.examples([chain]), strict=True):
                self.assertNotIn(normalized(t.example.text), held)
                self.assertLessEqual(len(r.history.topics), 15)
                if t.mode == "retain":
                    self.assertTrue(r.history.subject_active)
                    self.assertEqual(t.sources["subject"], "keep")
                if t.mode == "change":
                    name = " ".join(
                        w.value for w, y in zip(r.tokens, r.example.tags) if y.endswith("-subject")
                    )
                    self.assertEqual(name, t.expected.subject)
                if t.mode == "clear":
                    self.assertFalse(t.expected.subject)

    def test_context_and_augmentation_preserve_token_boundaries(self):
        train, _ = data.build(12, 4, 1)
        rows = list(data.examples(train))
        gen = random.Random(80)
        rng = np.random.default_rng(42)
        changed = 0
        for row in rows:
            variant = unseen_features(row, gen)
            self.assertEqual(row.example.tags, variant.example.tags)
            for a, b, label in zip(row.tokens, variant.tokens, row.example.tags, strict=True):
                if not label.endswith("subject") and label != "O":
                    self.assertEqual(a, b)
                self.assertEqual((a.start, a.end, len(a.value)), (b.start, b.end, len(b.value)))
                changed += a != b
        self.assertGreater(changed, 0)
        model = transfer(Replay(initialize(1, rng), {}), rows, rng)
        x = model.inputs(rows[0].tokens, rows[0].history)
        y = model.inputs(rows[0].tokens, rows[-1].history)
        self.assertNotEqual(x[0][-2:], y[0][-2:])
        score = measure(model, encode(model, rows))
        self.assertEqual(score["opening_total"], len(train))
        self.assertGreater(score["long_keep_total"], 0)

    def test_no_spurious_subject_or_lost_modifier(self):
        lex = SimpleNamespace(vocab={"known:word:графику": 1, "known:subject:общей": 2})
        for phrase, target, original, expected in [
            ("по графику", "графику", "", False),
            ("по общей биологии", "биологии", "общей биологии", False),
            ("по химии покажи", "химии", "химии покажи", True),
            ("сколько по зоологии", "зоологии", "", True),
        ]:

            def slot(text):
                return dict(name="subject", start=phrase.index(text), end=phrase.index(text) + len(text))

            prior = dict(
                question="count",
                question_confidence=0.98,
                actions=[dict(slots=[slot(original)] if original else [])],
            )
            self.assertEqual(supported_subject(prior, slot(target), tokenize(phrase), lex), expected)

    def test_preserve_filter_only_with_context(self):
        net = Mock()
        lex = SimpleNamespace(vocab={})
        tokens = tokenize("с этим фильтром сколько пар")
        actions = [dict(intent="schedule", slots=[], start=0, end=tokens[-1].end)]
        prior = dict(schema=1, version="b" * 64, actions=actions, question="day")
        fields = dict(subject="keep", group="keep", date="keep")
        net.predict.return_value = ("retain", "count", fields, actions, 0.99, 0.98)
        for h in (None, History(last="count", group_active=True)):
            self.assertIs(resolve(prior, net, tokens, h, lex), prior)
        h = History(last="count", group_active=True, subject_active=True)
        self.assertEqual(resolve(prior, net, tokens, h, lex)["tracking"]["subject"], "keep")
        for text in (
            "сбрось фильтр предмета",
            "кто ведёт по предмету",
            "удали заметку по предмету",
            "поменяй аудиторию по предмету",
            "поставь напоминание по фильтру",
        ):
            self.assertIs(resolve(prior, net, tokenize(text), h, lex), prior)

    def test_initial_errors_are_counted_per_chain(self):
        def row(index, ok):
            return dict(
                index=index,
                ok=ok,
                subject=ok,
                mode="retain" if index else "change",
                state=dict(subject="линейной алгебре"),
            )

        result = metrics([[row(0, False), row(1, False), row(2, True), row(3, False)], [row(0, False)]])
        self.assertEqual((result["initial_error"], result["repeat"]), (3, 1))
        self.assertEqual(result["opening_subject"], [0, 2])
        self.assertEqual(result["keep"], [1, 3])
