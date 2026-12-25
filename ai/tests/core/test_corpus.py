import random
import unittest
from collections import Counter
from unittest.mock import patch

from ai.evaluation.compare import cases, summary, unfamiliar_words
from ai.schema import INTENTS, QUESTIONS, decode, tokenize
from ai.training.corpus import annotate, augment, check_splits, dataset, family, normalized, training_lines


class CorpusTest(unittest.TestCase):
    def test_skip_only_generated_holdout_collisions(self):
        fixed = "free schedule узнаю расписание"
        with patch("ai.training.corpus.held_dialogues", return_value={"узнаю расписание"}), patch(
            "ai.training.corpus.training_lines", return_value=[fixed]
        ):
            with self.assertRaisesRegex(ValueError, "held-out"):
                dataset(variants=1)
        with patch("ai.training.corpus.held_dialogues", return_value={"занятия завтра"}), patch(
            "ai.training.corpus.training_lines", return_value=["free schedule занятия {date}", fixed]
        ), patch("ai.training.corpus.json.loads", return_value={"date": ["завтра"]}):
            train, _ = dataset(variants=1)
            self.assertEqual(train, [annotate(fixed)])

    def test_isolation_ignores_punctuation_context_and_declension(self):
        template = "free teacher КОГДА ведёт {teacher}?"
        self.assertEqual(family(template), family("setup teacher когда ведет {teacher.gen}"))
        with self.assertRaisesRegex(ValueError, "overlapping"):
            check_splits({"train": [template], "heldout": ["free teacher когда ведет {teacher:Орлов}"]})

    def test_templates_and_holdout(self):
        train = training_lines()
        keys = [(row.split()[0], family(row)) for row in train]
        self.assertEqual(len(keys), len(set(keys)))
        tests = cases()
        self.assertEqual(len(tests["diagnostic"]), 18)
        for name, size, minimum in (("unseen", 168, 10), ("fresh", 96, 6)):
            self.assertEqual(len(tests[name]), size)
            counts = Counter(tag for tag, _ in tests[name])
            for tag in (*INTENTS, "combined", "typo", "negation"):
                self.assertGreaterEqual(counts[tag], minimum)
        for name, size in (("challenge", 128), ("blind", 100)):
            rows = tests[name]
            self.assertEqual(len(rows), size)
            self.assertEqual(
                {tag for tag, _ in rows},
                {"note", "outside", "negation", "schedule", "followup", "combined", "control"},
            )
            for tag, item in rows:
                if tag == "outside":
                    self.assertEqual(set(item.intents), {"unknown"})
                if tag == "negation":
                    self.assertTrue(set(item.intents) <= {"unknown", "schedule"})
                if tag == "note":
                    self.assertEqual(item.tags.count("B-note"), 1)
        for name, count, per_question in (("questions", 132, 8), ("recheck", 96, 6)):
            self.assertEqual(len(tests[name]), count)
            for tag in QUESTIONS:
                subset = [e for label, e in tests[name] if label == tag]
                self.assertEqual(len(subset), per_question)
                self.assertTrue(all(e.question == tag for e in subset))
        examples = [row for name, caseset in tests.items() if name != "diagnostic" for row in caseset]
        self.assertEqual(len({normalized(e.text) for _, e in examples}), len(examples))
        for tag, example in examples:
            if tag in INTENTS:
                self.assertEqual(set(example.intents), {tag})
            if tag == "combined":
                self.assertEqual(len(set(example.intents)), 2)

    def test_form_values_and_offsets_survive_augmentation(self):
        item = annotate(
            "free schedule 📖 покажи {subject.acc} {date.day} у {group}",
            {"subject.acc": "лабораторную", "date.day": "в четверг", "group": "3/731"},
        )
        rng = random.Random(901)
        lengths = set()
        for index in range(120):
            row = augment(item, rng, index)
            lengths.add(len(row.text))
            self.assertEqual(row.tokens, tokenize(row.text))
            self.assertEqual(len(row.tags), len(row.tokens))
            slots = decode(row.tokens, row.intents, row.tags)[0]["slots"]
            self.assertEqual([s["name"] for s in slots], ["subject", "date", "group"])
            self.assertEqual(row.text[slots[-1]["start"] : slots[-1]["end"]], "3/731")
        self.assertGreater(len(lengths), 2)
        with self.assertRaises(ValueError):
            annotate("free schedule {date.invalid}", {"date": "завтра"})

    def test_unfamiliar_word_excludes_parameters_and_either_models_known_words(self):
        item = annotate("free teacher Ещё подскажи, у {teacher:Широковой} окошечко {date:завтра}?")
        vocabs = [{"w:еще": 1}, {"w:подскажи": 1, "w:у": 2, "ок": 3}]
        self.assertEqual(unfamiliar_words(item, vocabs), ["окошечко"])

    def test_comparison_distinguishes_unsafe_predictions_and_inexact_slots(self):
        read = [
            {"intent": "schedule", "start": 0, "end": 7, "slots": [{"name": "group", "start": 2, "end": 7}]}
        ]
        write = [dict(read[0], intent="change_group")]
        partial = [dict(read[0], slots=[])]
        rows = [
            {
                "expected": read,
                "baseline": {"actions": write, "confidence": 0.95},
                "candidate": {"actions": read, "confidence": 0.93},
            },
            {
                "expected": read,
                "baseline": {"actions": read, "confidence": 0.9},
                "candidate": {"actions": partial, "confidence": 0.45},
            },
        ]
        result = summary(rows, 0.7)
        self.assertEqual(result["corrected"], 1)
        self.assertEqual(result["regressed"], 1)
        self.assertEqual(result["baseline"]["confident_false_changes"], 1)
        self.assertEqual(result["candidate"]["intents"], 2)
        self.assertEqual(result["candidate"]["exact"], 1)
        self.assertEqual(result["candidate"]["confident_errors"], 0)
        self.assertEqual(result["candidate"]["slot_f1"], 0.6667)
