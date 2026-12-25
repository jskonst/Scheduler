import json
import tempfile
import unittest
from collections import Counter
from pathlib import Path

import numpy as np

from ai.dialogue import History, focus, trajectory, vocabulary
from ai.evaluation.dialogues import historical_losses, streaks
from ai.model.checkpoint import read_weights
from ai.schema import WRITE_INTENTS, decode
from ai.training.corpus import annotate, normalized
from ai.training.dialogue.history import episodes
from ai.training.dialogue.history.rollout import held_out
from ai.training.dialogue.history.sequences import Frame, Step
from ai.training.dialogue.trajectory.train import extend


def step(text, topic, mode="follow"):
    return Step(History(), mode, annotate("free schedule." + topic + " " + text))


class Script:
    def __init__(self, outputs):
        self.outputs = iter(outputs)
        self.states = []

    def parse(self, text, history=None):
        self.states.append(history)
        topic, mode = next(self.outputs)
        return dict(
            actions=[dict(intent="schedule", slots=[])],
            confidence=0.99,
            question=topic,
            question_confidence=0.99,
            relation=mode,
        )


class TrajectoryTest(unittest.TestCase):
    def test_errors_survive_until_a_real_recovery(self):
        chain = [
            step("покажи начало", "first", "new"),
            step("теперь посчитай", "count"),
            step("не то, я про число", "count"),
            step("какой итог", "count", "carry"),
        ]
        actor = Script([("last", "new"), ("lunch", "follow"), ("count", "follow"), ("count", "carry")])
        stats, rows = Counter(), []
        episodes.play(actor, chain, stats, rows)
        self.assertIsNone(actor.states[0])
        self.assertEqual(actor.states[2].topics, ("lunch", "last"))
        self.assertEqual(actor.states[3].topics, ("count", "lunch", "last"))
        self.assertEqual(stats["correct"], 2)
        self.assertEqual(stats["recovered"], 1)
        self.assertEqual(stats["after_error_examples"], 2)
        self.assertEqual(len(rows), 5)
        self.assertEqual(rows[2].history, actor.states[2])
        self.assertEqual(rows[2].example.question, "count")
        self.assertEqual(stats["complete"], 0)

    def test_recall_uses_only_observed_topics(self):
        example = step("верни что насчёт конца", "last", "recall")
        seen = [Frame("first"), Frame("count")]
        self.assertIsNone(episodes.label(example, seen))
        self.assertIsNone(episodes.label(step("где она", "last", "detail"), seen))
        labeled = episodes.label(example, seen + [Frame("last"), Frame("last")])
        self.assertEqual(labeled.reference, 3)

    def test_train_data_is_private_to_split_and_state_resets(self):
        class Day:
            def parse(self, text, history=None):
                return Script([("day", "new")]).parse(text, history)

        held = held_out()
        rows, stats = episodes.collect(Day(), 811, 12, held)
        self.assertEqual(stats["turns"], 150)
        self.assertEqual(stats["chains"], 12)
        self.assertGreater(stats["after_error_examples"], 0)
        self.assertFalse(held & {normalized(row.example.text) for row in rows})
        self.assertTrue(all(0 < len(row.history.topics) < 15 for row in rows))

    def test_no_override_of_conflict_write_or_missing_reference(self):
        h = History("first", topics=("first",))
        row = step("а когда домой", "last").example
        turn = dict(
            question="last",
            question_confidence=0.99,
            confidence=0.99,
            relation="follow",
            actions=decode(row.tokens, row.intents, row.tags),
        )
        prior = dict(schema=1, version="v", confidence=0.11, actions=[dict(intent="schedule", slots=[])])
        for blocked in [
            dict(prior, conflict="ask_kind"),
            *(dict(prior, actions=[dict(intent=intent, slots=[])]) for intent in WRITE_INTENTS),
        ]:
            self.assertIs(trajectory.resolve(blocked, turn, row.tokens, h, turn), blocked)
        self.assertIs(trajectory.resolve(prior, dict(turn, relation="recall"), row.tokens, h), prior)

    def test_return_requires_a_matching_history_and_consistent_slots(self):
        h = History("first", "last", topics=("first", "last"))
        row = step("повтори последнюю за {date:среду}", "last").example
        turn = dict(
            question="last",
            question_confidence=0.99,
            confidence=0.99,
            reference=2,
            relation="recall",
            actions=decode(row.tokens, row.intents, row.tags),
        )
        prior = dict(
            schema=1,
            version="v",
            question="last",
            question_confidence=0.98,
            confidence=0,
            actions=turn["actions"],
        )
        self.assertEqual(trajectory.resolve(prior, turn, row.tokens, h, turn)["reference"], 2)
        other = dict(turn, actions=[dict(intent="schedule", slots=[])])
        self.assertIs(trajectory.resolve(prior, other, row.tokens, h, turn), prior)

    def test_parameters_are_independent_and_checkpoint_validated(self):
        rng = np.random.default_rng(42)
        rows = [step("что первое", "first")]
        vocab = vocabulary(rows)
        base = focus.Focus(focus.initialize(len(vocab), rng), vocab)
        branch = extend(base, rows, rng)
        self.assertFalse(np.shares_memory(base.params["embedding"], branch.params["embedding"]))
        self.assertNotIn("trail:first:0", base.vocab)
        self.assertIn("trail:first:0", branch.vocab)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "policy.npz"
            weights = {"trajectory." + k: v for k, v in branch.params.items()}
            np.savez(path, **weights, **{"trajectory.vocab": json.dumps(branch.vocab)})
            with np.load(path, allow_pickle=False) as data:
                params, loaded = read_weights(data, "trajectory.")
                self.assertEqual(loaded, branch.vocab)
                self.assertTrue(np.array_equal(params["embedding"], branch.params["embedding"]))
            np.savez(path, **weights, **{"trajectory.vocab": json.dumps(base.vocab)})
            with np.load(path, allow_pickle=False) as data, self.assertRaises(ValueError):
                read_weights(data, "trajectory.")

    def test_paired_losses_and_chain_boundaries(self):
        def report(hits):
            return {
                "long": {
                    "Turns": [
                        dict(Case=i // 3, Text=str(i), Want={}, Match=hit) for i, hit in enumerate(hits)
                    ]
                }
            }

        base = report([True, False, False, False, True])
        self.assertEqual(streaks(base["long"]["Turns"]), dict(streaks=2, repeated=1, longest=2))
        current = report([True, True, False, True, True])
        losses = historical_losses(report([True] * 5), base, current)
        self.assertEqual(losses["long"], dict(lost=3, restored=2, remaining=[2]))
        current["long"]["Turns"][0]["Text"] = "другой пример"
        with self.assertRaises(ValueError):
            historical_losses(report([True] * 5), base, current)
