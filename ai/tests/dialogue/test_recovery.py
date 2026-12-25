import random
import tempfile
import unittest
from collections import Counter
from pathlib import Path

import numpy as np

from ai import dialogue
from ai.dialogue import History, memory
from ai.evaluation.dialogues import after_mistakes, compare_recovery
from ai.model import network
from ai.runtime import Model
from ai.training.corpus import lines, normalized
from ai.training.dialogue.history import sequences
from ai.training.dialogue.history.retrain import extend, with_branch
from ai.training.dialogue.history.rollout import Tutor, collect, held_out, prediction


class WrongTopic:
    def __init__(self):
        self.inputs = []

    def parse(self, text, history=None):
        self.inputs.append((text, history))
        return {
            "actions": [{"intent": "schedule", "slots": []}],
            "question": "count",
            "confidence": 0.99,
            "question_confidence": 0.99,
        }


class RecoveryTest(unittest.TestCase):
    def test_rollout_uses_predictions_not_answers(self):
        teacher = WrongTopic()
        samples, stats = collect(teacher, 8, 41, held_out())
        self.assertEqual(len(teacher.inputs), 92)
        self.assertEqual(stats["turns"], 92)
        self.assertGreater(stats["with_history"], 0)
        self.assertEqual(stats["recovered"], 0)
        self.assertTrue(all(set(s.history.topics) == {"count"} for s in samples))
        self.assertTrue(any(s.example.question not in ("", "count") for s in samples))
        self.assertEqual(
            [(t, h) for t, h in teacher.inputs if h], [(s.example.text, s.history) for s in samples]
        )

    def test_topic_correction_keeps_selected_group(self):
        tutor = Tutor(random.Random(73), True)
        target = sequences.Frame("current", "ИБ-11")
        for form in tutor.forms["focus"]:
            tutor.forms["focus"] = [form]
            frames = [sequences.Frame("day", target.group)]
            sequences.advance(tutor.fix(frames, target), frames)
            self.assertEqual(frames[0], target, form)

    def test_repairs_reconstruct_target(self):
        tutor = Tutor(random.Random(4), True)
        before = sequences.Frame("gaps", "КП-57", "в среду", "30")
        for target in (
            sequences.Frame("first", "КП-57", "в среду"),
            sequences.Frame("lunch", "КП-57", "в среду", "тридцать пять"),
            sequences.Frame("gaps", "КП-57", "в среду", "42"),
            sequences.Frame("gaps", "КП-57", "в пятницу", "30"),
            sequences.Frame("gaps", "2/173", "в среду", "30"),
            sequences.Frame("last", "", "завтра"),
        ):
            frames = [before]
            step = tutor.fix(frames, target)
            sequences.advance(step, frames)
            self.assertEqual(frames[0], target)
        question = tutor.example(
            sequences.state([before]), "follow", "last", "последнюю пару меня интересует когда", {}
        )
        frames = [before]
        sequences.advance(question, frames)
        self.assertEqual(frames[0].group, before.group)

    def test_missing_and_invalid_predictions_are_not_saved(self):
        text = "проверь прошлый ответ"
        reply = WrongTopic().parse(text)
        for field in (
            {"confidence": 0.3},
            {"question_confidence": 0.5},
            {"relation": "recall", "reference": 3},
            {"actions": [{"intent": "change_group", "slots": []}]},
        ):
            self.assertIsNone(prediction({**reply, **field}, text, [sequences.Frame("count")]))
        frames = [sequences.Frame("count", "4/013", "завтра"), sequences.Frame("last")]
        self.assertEqual(prediction({**reply, "relation": "recall", "reference": 1}, text, frames), frames[0])

    def test_recovery_checkpoint_and_frozen_parameters(self):
        rows, _ = sequences.build(count=4)
        rng = np.random.default_rng(42)
        vocab = dialogue.vocabulary(rows[0])
        base = Model(
            network.initialize(len(vocab), rng, questions=True),
            vocab,
            dialogue.Dialogue(dialogue.initialize(len(vocab), rng), vocab),
            memory.Memory(memory.initialize(len(vocab), rng), vocab),
        )
        copy = extend(base.recall, rows[1], rng)
        self.assertGreater(len(copy.vocab), len(vocab))
        self.assertTrue(
            np.array_equal(copy.params["embedding"][: len(vocab) + 1], base.recall.params["embedding"])
        )
        copy.params["pointer"] += 1
        self.assertFalse(np.array_equal(copy.params["pointer"], base.recall.params["pointer"]))
        self.assertRaises(ValueError, Model, base.params, base.vocab, base.conversation, None, copy)
        new = with_branch(base, copy)
        self.assertNotEqual(base.version, new.version)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "model.npz"
            new.save(path)
            loaded = Model.load(path)
            h = History("count", topics=("count",))
            text = "меня не так поняли"
            self.assertEqual(loaded.parse(text, history=h), new.parse(text, history=h))
            self.assertEqual(loaded.parse(text)["actions"], base.parse(text)["actions"])

    def test_replay_does_not_cross_dialogues_or_count_non_schedule(self):
        def row(case, text, match, kind="count"):
            return dict(
                Case=case,
                Text=text,
                Match=match,
                Tag="topic",
                Before={"Date": "2026-12-24"},
                Want={"Question": {"Kind": kind}},
            )

        start = row(1, "ошибка", False)
        fix = row(1, "исправление", False)
        outside = row(1, "другое", False, "skip")
        cases = [start, fix, outside, start, row(2, "новый диалог", True)]
        self.assertEqual(list(after_mistakes(cases)), [fix])
        report = compare_recovery(cases, {"Turns": [dict(fix, Match=True)]})
        self.assertEqual(report["fixed"], 1)
        with self.assertRaises(ValueError):
            compare_recovery(cases, {"Turns": [dict(fix, Before={})]})

    def test_correction_inherits_topic_only_when_relation_is_clear(self):
        action = {"intent": "schedule", "slots": [{"name": "group", "start": 2, "end": 7}]}
        turn = dict(
            relation="carry", actions=[action], question="day", confidence=0.97, question_confidence=0.48
        )
        history = History("next", topics=("next",))
        result = memory.bind_replacement(turn, history)
        self.assertEqual(result["question"], "next")
        self.assertEqual(result["actions"][0]["intent"], "next_lesson")
        self.assertEqual(turn["actions"][0]["intent"], "schedule")
        for update in (
            {"confidence": 0.54},
            {"relation": "follow"},
            {"relation": "new"},
            {"actions": [dict(action, slots=[{"name": "minutes"}])]},
        ):
            candidate = {**turn, **update}
            self.assertEqual(memory.bind_replacement(candidate, history), candidate)
        write = {"actions": [{"intent": "daily_off", "slots": []}], "confidence": 0.98}
        self.assertEqual(memory.recover(write, turn, history), write)

    def test_recovery_drops_old_reference_on_topic_change(self):
        h = History("count", "gaps", topics=("count", "gaps"))
        action = {"intent": "schedule", "slots": []}
        previous = dict(
            actions=[action],
            confidence=0.73,
            question_confidence=0.94,
            question="gaps",
            relation="recall",
            reference=2,
        )
        update = dict(
            actions=[action], confidence=0.99, question_confidence=0.98, question="last", relation="follow"
        )
        answer = memory.recover(previous, update, h)
        self.assertEqual(answer["question"], "last")
        self.assertNotIn("reference", answer)

    def test_holdout(self):
        records = [row.split("\t") for row in lines("evaluation/dialogue/recovery.tsv")]
        self.assertEqual(Counter(Counter(row[0] for row in records).values()), {n: 2 for n in range(8, 16)})
        texts = {normalized(row[1]) for row in records}
        self.assertEqual(len(texts), 184)
        self.assertFalse(
            texts
            & {
                normalized(s.split("\t")[1])
                for file in ("long", "extended", "legacy", "recheck", "unseen")
                for s in lines("evaluation/dialogue/" + file + ".tsv")
            }
        )
        retries = [line.split("\t") for line in lines("evaluation/dialogue/retries.tsv")]
        self.assertEqual(len(retries), 68)
        self.assertEqual(len({n for n, _ in retries}), 68)
        self.assertEqual(len(texts | {normalized(x) for _, x in retries}), 252)
        self.assertTrue(texts | {normalized(x) for _, x in retries} <= held_out())
