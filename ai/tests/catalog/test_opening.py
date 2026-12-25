import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

import numpy as np

from ai.dialogue import History
from ai.dialogue.opening import Opening, initialize, vocabulary
from ai.dialogue.opening.resolve import feasible, resolve
from ai.evaluation.opening_dialogues import NAMES, UNSEEN, casual, fresh, legacy, unseen
from ai.model import features, network
from ai.runtime import Model
from ai.schema import decode, tokenize
from ai.training.corpus import annotate, normalized
from ai.training.dialogue.opening.data import COURSES, VALID, build


class OpeningTest(unittest.TestCase):
    def test_isolation(self):
        rows, dev = build(2917, 24000, 1800)
        train = {normalized(r.text) for r in rows}
        self.assertEqual(len(train), len(rows))
        self.assertFalse(set(COURSES).intersection(VALID))
        self.assertTrue(train.isdisjoint(normalized(r.text) for r in dev))
        names = {r[0].casefold() for r in COURSES + VALID + NAMES}
        names.update(t[2].casefold() for c in legacy() for t in c if t[2])
        self.assertTrue(names.isdisjoint(n.casefold() for n, _ in UNSEEN))
        for suite in (fresh, legacy, unseen, casual):
            self.assertTrue(train.isdisjoint(normalized(t[1]) for c in suite() for t in c))

    def test_only_complete_switch_can_replace_history(self):
        row = annotate("free schedule.day теперь для {group:ТК-07} {date:завтра} занятия по {subject:праву}")
        (action,) = decode(row.tokens, row.intents, row.tags)
        prior = dict(schema=1, version="test", actions=[dict(action, intent="unknown")], confidence=0.4)
        branch = Mock()
        branch.predict.return_value = (action, "day", 0.97, 0.98)
        history = History(last="count")
        self.assertEqual(resolve(prior, branch, row.tokens, history)["actions"], [action])
        branch.predict.reset_mock()
        for text in (
            "а теперь завтра",
            "теперь пары по праву",
            "теперь для ТК-07 пары по праву",
            "теперь верни прежние пары по праву завтра у ТК-07",
        ):
            self.assertIs(resolve(prior, branch, tokenize(text), history), prior)
        self.assertIs(resolve(prior, branch, row.tokens, History(last="count", pending="date")), prior)
        branch.predict.assert_not_called()

    def test_confident_history_only_allows_lengthening_same_subject(self):
        row = annotate(
            "free schedule.day покажи расписание у {group:1/315} {date:завтра} по {subject:физике плазмы}"
        )
        (action,) = decode(row.tokens, row.intents, row.tags)
        short = dict(action, slots=[*action["slots"][:-1], dict(action["slots"][-1], end=row.tokens[-2].end)])
        prior = dict(
            schema=1, version="test", actions=[short], confidence=0.97, question="day", relation="follow"
        )
        branch = Mock()
        history = History(last="count")
        branch.predict.return_value = (action, "day", 0.97, 0.98)
        out = resolve(prior, branch, row.tokens, history)
        self.assertEqual(out["actions"], [action])
        self.assertEqual(out["relation"], prior["relation"])
        branch.predict.return_value = (action, "last", 0.98, 0.99)
        self.assertIs(resolve(prior, branch, row.tokens, history), prior)

    def test_mask_requires_same_reading(self):
        row = annotate("free schedule.day для {group:2/134} {date:завтра} пары по {subject:геодезии}")
        (action,) = decode(row.tokens, row.intents, row.tags)
        first = action, "day", 0.62, 0.99
        branch = Opening({}, {})
        for other in ((action, "last", 0.94, 0.96), (dict(action, slots=[]), "day", 0.98, 0.93)):
            branch._predict = Mock(side_effect=[first, other])
            self.assertEqual(branch.predict(row.tokens), first)
        branch._predict = Mock(side_effect=[first, (action, "day", 0.95, 0.97)])
        self.assertEqual(branch.predict(row.tokens), (action, "day", 0.95, 0.97))

    def test_non_schedule_and_idioms(self):
        for text in (
            "отмени пары по логике завтра",
            "занятия по химии или по логике",
            "выгрузи расписание по геометрии",
            "напомни про химию завтра",
            "сколько по итогу занятий",
            "на сегодня список пар по порядку",
            "где преподаватель по физике",
            "поменяй кабинет по химии завтра",
            "пришли расписание ежедневно по будням",
            "кто ведёт пару по химии",
        ):
            self.assertFalse(feasible(tokenize(text)), text)

    def test_structural_checks(self):
        row = annotate(
            "free schedule.first у {group:1/305} первая пара по {subject:морской геологии} {date:завтра}"
        )
        (action,) = decode(row.tokens, row.intents, row.tags)
        prior = dict(schema=1, version="test", actions=[dict(action, intent="unknown")], confidence=0.4)
        branch = Mock()
        branch.predict.return_value = (action, "first", 0.97, 0.98)
        result = resolve(prior, branch, row.tokens)
        self.assertEqual(result["actions"], [action])
        self.assertEqual(result["tracking"], dict(date="set", group="set", subject="set"))
        for slots in (action["slots"][1:], action["slots"][:-1], action["slots"] * 2):
            branch.predict.return_value = (dict(action, slots=slots), "first", 0.97, 0.98)
            self.assertIs(resolve(prior, branch, row.tokens), prior)
        for p, q in ((0.35, 0.97), (0.97, 0.35)):
            branch.predict.return_value = (action, "first", p, q)
            self.assertIs(resolve(prior, branch, row.tokens), prior)

    def test_checkpoint_and_context(self):
        row = annotate("free schedule.day завтра у {group:3/607} пары по {subject:геодезии}")
        vocab = features.vocabulary([row])
        rng = np.random.default_rng(42)
        words = vocabulary([row])
        params = network.initialize(len(vocab), rng, questions=True)
        old = Model(params, vocab)
        branch = Opening(initialize(len(words), rng), words)
        model = Model(params, vocab, opening=branch)
        self.assertNotEqual(model.version, old.version)
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "model.npz"
            model.save(path)
            restored = Model.load(path)
            self.assertEqual(restored.version, model.version)
            self.assertEqual(restored.opening.predict(row.tokens), branch.predict(row.tokens))
            with np.load(path) as arrays:
                data = dict(arrays)
            data["opening.question"][0, 0] += 1
            np.savez(path, **data)
            with self.assertRaises(ValueError):
                Model.load(path)
        branch.predict = Mock(side_effect=AssertionError)
        for context in ("setup", "lesson"):
            model.parse(row.text, context)
        model.parse(row.text, history=History(last="day"))
        branch.predict.assert_not_called()
