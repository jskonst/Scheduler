import unittest

from ai.dialogue import History, focus
from ai.model.sequence import align_clauses
from ai.schema import decode
from ai.training.corpus import annotate, normalized
from ai.training.dialogue.focus.train import build
from ai.training.dialogue.history.rollout import held_out


def prediction(text, question, mode):
    row = annotate("free schedule " + text)
    actions = decode(row.tokens, row.intents, row.tags)
    turn = dict(question=question, relation=mode, actions=actions, confidence=0.99, question_confidence=0.99)
    return row.tokens, turn


class FocusTest(unittest.TestCase):
    def test_examples_are_reserved(self):
        rows, dev = build(42, 1400, 100)
        train = {normalized(row.example.text) for row in rows}
        self.assertFalse(train & held_out())
        self.assertFalse(train & {normalized(row.example.text) for row in dev})
        self.assertEqual({row.mode for row in rows}, set(focus.MODES))
        for row in rows:
            if row.mode == "recall":
                self.assertEqual(row.reference, row.history.topics.index(row.example.question) + 1)

    def test_read_only_specialist_rejects_stale_topics_and_invalid_details(self):
        h = History("count", "first", topics=("count", "first"))
        tokens, recall = prediction("повтори начало", "first", "recall")
        prior = dict(schema=1, version="v", **prediction("повтори начало", "day", "follow")[1])
        self.assertIs(focus.resolve(prior, recall, tokens, h), prior)
        recall["reference"] = 2
        updated = focus.resolve(prior, recall, tokens, h)
        self.assertEqual(updated["reference"], 2)
        self.assertEqual(updated["question"], "first")
        self.assertEqual(updated["version"], "v")
        conflict = dict(prior, conflict="ask_group")
        self.assertIs(focus.resolve(conflict, recall, tokens, h), conflict)
        self.assertIs(focus.resolve(prior, dict(recall, confidence=0.5), tokens, h), prior)
        detail = prediction("кто читает", "count", "detail")[1]
        self.assertIs(focus.resolve(prior, detail, tokens, h), prior)

    def test_no_override_of_requested_write(self):
        history = History("count", topics=("count",))
        tokens, turn = prediction("про {group:1/212}", "count", "carry")
        for intent in (
            "register",
            "daily_on",
            "daily_off",
            "lesson_room",
            "note",
            "reminder",
            "change_group",
        ):
            old = dict(schema=1, version="v", actions=[{"intent": intent}], confidence=0.99)
            self.assertIs(focus.resolve(old, turn, tokens, history), old)

    def test_boundaries_do_not_move_slots(self):
        for phrase in (
            "free change_group выбери {group:ИВ-51}, | daily_on пришли в {time:07:35}",
            "free schedule глянь {date:сегодня} | export и отправь мне в {format:CSV}",
        ):
            row = annotate(phrase)
            expected = decode(row.tokens, row.intents, row.tags)
            actions = decode(row.tokens, row.intents, row.tags)
            actions[0]["end"] = row.tokens[-3].end
            actions[1]["start"] = row.tokens[-2].start
            align_clauses(row.tokens, actions)
            self.assertEqual(actions, expected)
