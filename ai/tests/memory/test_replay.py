import io
import json
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

import numpy as np

from ai.dialogue import History, audit
from ai.dialogue.replay import Replay
from ai.dialogue.replay.resolve import resolve
from ai.model import network
from ai.model.checkpoint import read_weights
from ai.schema import TAGS, tokenize
from ai.training.corpus import normalized
from ai.training.dialogue.replay.data import build, held_out
from ai.training.dialogue.replay.engine import replay
from ai.training.dialogue.replay.train import encode, ideal, mask_subjects, mine, transfer
from ai.training.dialogue.tracking.train import batches


class ReplayTest(unittest.TestCase):
    def test_isolation_and_heads(self):
        train, dev = build(182, 38, 9)
        rows = list(ideal(train))
        texts = {normalized(r.example.text) for r in rows}
        self.assertTrue(texts.isdisjoint(normalized(t.example.text) for chain in dev for t in chain))
        self.assertTrue(texts.isdisjoint(held_out()))
        rng = np.random.default_rng(108)
        base = SimpleNamespace(auditor=audit.Audit(audit.initialize(1, rng), {}))
        model = transfer(base, rows, rng)
        x, y = next(batches(encode(model, rows)))
        grads = network.gradients(model.params, x, y, None)
        for key in ("track_subject", "track_date", "track_group", "question", "action", "slot"):
            self.assertGreater(float(abs(grads[key]).max()), 1e-6)
        weights = {"replay." + k: v for k, v in model.params.items()}
        weights["replay.vocab"] = json.dumps(model.vocab)
        copy = Replay(*read_weights(weights, "replay."))
        self.assertEqual(
            copy.predict(rows[1].tokens, rows[1].history), model.predict(rows[1].tokens, rows[1].history)
        )

    def test_masking_keeps_context_and_other_slots(self):
        train, _ = build(92, 12, 2)
        rows = list(ideal(train))
        rng = np.random.default_rng(108)
        base = SimpleNamespace(auditor=audit.Audit(audit.initialize(1, rng), {}))
        model = transfer(base, rows, rng)
        x, y = next(batches(encode(model, rows)))
        before = x.copy()
        mask_subjects(x, y[1], model.vocab, rng)
        other = ~np.isin(y[1], [TAGS.index("B-subject"), TAGS.index("I-subject")])
        self.assertTrue(np.array_equal(before[other], x[other]))
        self.assertTrue(np.any(x != before))
        for key in History().codes():
            idx = model.vocab[key]
            self.assertTrue(np.array_equal(before == idx, x == idx))
        self.assertTrue(np.array_equal(before[:, :, 0], x[:, :, 0]))

    def test_wrong_prediction_is_fed_back_and_mined(self):
        train, _ = build(27, 1, 1)
        chain = train[0][:2]
        wrong_history = dict(last="last", topics=["last"], group_active=True)
        output = []
        for i, t in enumerate(chain):
            output.append(dict(text=t.example.text, history=wrong_history if i else {}))
            output.append(
                dict(Resolved=False, Query=dict(Question={"Kind": ""}, Pending="", Offset=0, Group=""))
            )
        proc = SimpleNamespace(
            stdin=io.StringIO(), stdout=io.StringIO("".join(json.dumps(r) + "\n" for r in output))
        )
        model = Mock()
        model.parse.return_value = {}
        records, stats = replay(proc, model, [chain])
        self.assertEqual(stats["consecutive"], 1)
        self.assertEqual(model.parse.call_args.kwargs["history"].last, "last")
        self.assertIsNone(model.parse.call_args_list[0].kwargs["history"])
        samples, failures = mine([chain], records)
        self.assertEqual(len(samples), 7)
        self.assertEqual(sum(failures.values()), 2)
        self.assertEqual(samples[-1].history.last, "last")
        self.assertEqual(json.loads(proc.stdin.getvalue().splitlines()[0]), [t.example.text for t in chain])

    def test_replay_never_changes_settings(self):
        h = History(last="count", topics=("count",), subject_active=True)
        net = Mock()
        for intent in ("change_group", "lesson_room", "daily_off", "note", "reminder", "register"):
            prior = dict(actions=[dict(intent=intent, slots=[])])
            self.assertIs(resolve(prior, net, tokenize("все занятия этой группы"), h), prior)
        prior = dict(actions=[dict(intent="schedule", slots=[])])
        for text in (
            "отмени все пары",
            "добавь напоминание по истории",
            "запиши все задания",
            "не присылай расписание по математике",
        ):
            self.assertIs(resolve(prior, net, tokenize(text), h), prior)
        net.predict.assert_not_called()

    def test_filter_reset_and_uncertainty(self):
        h = History(last="count", topics=("count",), subject_active=True, group_active=True)
        net = Mock()
        text = tokenize("весь список занятий")
        actions = [dict(intent="schedule", start=0, end=text[-1].end, slots=[])]
        prior = dict(schema=1, version="a" * 64, actions=actions)
        fields = dict(group="keep", date="keep", subject="reset")
        net.predict.return_value = ("clear", "day", fields, actions, 0.99, 0.98)
        self.assertEqual(resolve(prior, net, text, h)["tracking"], fields)
        self.assertIs(resolve(prior, net, tokenize("не снимай фильтр по физике"), h), prior)
        net.predict.return_value = ("ask", "count", {}, actions, 0.99, 0.1)
        choice = resolve(prior, net, tokenize("история или матан, не знаю какой предмет"), h)
        self.assertEqual(choice["review"], "clarify")
        self.assertNotIn("tracking", choice)
        self.assertIs(resolve(prior, net, text, None), prior)
        clash = dict(prior, conflict="ask_kind")
        query = tokenize("не помню по химии или по биологии")
        self.assertEqual(resolve(clash, net, query, h)["review"], "clarify")
        date = dict(prior, conflict="ask_date")
        self.assertIs(resolve(date, net, query, h), date)
        self.assertIs(resolve(prior, net, tokenize("откати назад предмет и дату"), h), prior)

    def test_removing_filter_preserves_implicit_count(self):
        h = History(last="count", topics=("count",), subject_active=True, group_active=True)
        net = Mock()
        text = tokenize("без ограничения по дисциплине")
        actions = [dict(intent="schedule", start=0, end=text[-1].end, slots=[])]
        fields = dict(group="keep", date="keep", subject="reset")
        prior = dict(schema=1, version="a" * 64, actions=actions, tracking=fields, question="count")
        net.predict.return_value = ("clear", "day", fields, actions, 0.99, 0.98)
        self.assertIs(resolve(prior, net, text, h), prior)

    def test_opening_requires_agreement_on_all_slots_and_topic(self):
        tokens = tokenize("сколько у 4/123 в среду пар по математике")
        slots = [
            dict(name=name, start=tokens[i].start, end=tokens[i].end)
            for name, i in [("group", 2), ("date", 4), ("subject", -1)]
        ]
        actions = [dict(intent="schedule", start=0, end=tokens[-1].end, slots=slots)]
        prior = dict(actions=actions, question="count", question_confidence=0.6)
        net = Mock()
        net.predict.return_value = ("change", "count", {}, actions, 0.99, 0.98)
        self.assertEqual(resolve(prior, net, tokens, None)["question_confidence"], 0.98)
        net.predict.return_value = ("change", "day", {}, actions, 0.99, 0.98)
        self.assertIs(resolve(prior, net, tokens, None), prior)
        net.predict.return_value = ("change", "count", {}, [dict(slots=slots[:-1])], 0.99, 0.98)
        self.assertIs(resolve(prior, net, tokens, None), prior)

    def test_change_does_not_replace_a_confident_repair_or_create_a_filter_on_carry(self):
        net = Mock()
        for text, active in [("я про алгебру говорил", True), ("по тому же принципу посчитай", False)]:
            tokens = tokenize(text)
            h = History(last="count", topics=("count",), group_active=True, subject_active=active)
            fields = dict(group="keep", date="keep", subject="set")
            actions = [
                dict(
                    intent="schedule",
                    start=0,
                    end=tokens[-1].end,
                    slots=[dict(name="subject", start=tokens[1].start, end=tokens[-1].end)],
                )
            ]
            prior = dict(
                schema=1,
                version="a" * 64,
                actions=[dict(intent="schedule", slots=[])],
                confidence=0.99,
                relation="carry",
                tracking=dict(fields, subject="reset"),
            )
            if active:
                prior.update(transition="repair", tracking=fields)
                prior["actions"][0]["slots"].append(
                    dict(name="subject", start=tokens[2].start, end=tokens[2].end)
                )
            net.predict.return_value = ("change", "day", fields, actions, 0.99, 0.98)
            self.assertIs(resolve(prior, net, tokens, h), prior)
        self.assertEqual(net.predict.call_count, 2)
