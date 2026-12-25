import tempfile
import unittest
from pathlib import Path

import numpy as np

from ai.evaluation.diagnostic import examples
from ai.model import features, network
from ai.runtime import Model
from ai.schema import QUESTIONS, decode, tokenize
from ai.server import parse_request
from ai.training.corpus import annotate, dataset


class NetworkTest(unittest.TestCase):
    def test_derivatives_with_padding_and_reused_features(self):
        params = network.initialize(3, np.random.default_rng(42), width=2, hidden=2, questions=True)
        params = {name: arr.astype(np.float64) for name, arr in params.items()}
        indices = features.batch([[[1, 2, 2], [1, 3], [1]], [[2], [3, 1]]])
        labels = (np.array([[1, 0], [1, 4], [2, 0]]), np.array([[3, 4], [5, 0], [0, 0]]))
        labels += (np.array([QUESTIONS.index("count"), -1]),)
        valid = indices[:, :, 0] != 0

        def loss():
            predictions, _ = network.forward(params, indices)
            token_loss = -sum(
                np.log(head[valid][np.arange(valid.sum()), target[valid]]).mean()
                for head, target in zip(predictions[:2], labels[:2], strict=True)
            )
            return token_loss - np.log(predictions[2][0, labels[2][0]]) / len(labels[2])

        grads = network.gradients(params, indices, labels, None)
        np.testing.assert_array_equal(grads["embedding"][0], 0)
        step = 1e-5
        for key, values in params.items():
            numeric = np.zeros_like(values)
            for index in np.ndindex(values.shape):
                if key == "embedding" and index[0] == 0:
                    continue
                old = values[index]
                values[index] = old + step
                above = loss()
                values[index] = old - step
                below = loss()
                values[index] = old
                numeric[index] = (above - below) / (2 * step)
            np.testing.assert_allclose(grads[key], numeric, rtol=1e-5, atol=1e-8, err_msg=key)

    def test_question_labels_and_checkpoint(self):
        item = annotate("free schedule.lunch когда есть время поесть")
        self.assertEqual(item.question, "lunch")
        self.assertEqual(set(item.intents), {"schedule"})
        for bad in (
            "free note.count добавь",
            "free schedule.next что дальше",
            "free schedule.x что",
            "free schedule.gaps окна | export выгрузи",
        ):
            with self.assertRaises(ValueError):
                annotate(bad)
        vocab = features.vocabulary([item])
        params = network.initialize(len(vocab), np.random.default_rng(100), questions=True)
        params["action.bias"][1] = 50
        params["question.bias"][QUESTIONS.index("lunch")] = 50
        model = Model(params, vocab)
        with tempfile.TemporaryDirectory() as work:
            path = Path(work) / "questions.npz"
            model.save(path)
            parsed = Model.load(path).parse(item.text)
        self.assertEqual(parsed["question"], "lunch")
        self.assertGreater(parsed["question_confidence"], 0.99)

    def test_weights_round_trip_and_integrity(self):
        vocab = features.vocabulary([annotate("free schedule 📅 расписание {group:4/148}")])
        model = Model(network.initialize(len(vocab), np.random.default_rng(11)), vocab)
        with tempfile.TemporaryDirectory() as work:
            path = Path(work) / "model.npz"
            model.save(path)
            self.assertEqual(model.parse("пары завтра"), Model.load(path).parse("пары завтра"))
            with self.assertRaises(FileExistsError):
                model.save(path)
            model.params["slot"][0, 0] += 1
            invalid = Path(work) / "invalid.npz"
            model.save(invalid)
            with self.assertRaisesRegex(ValueError, "version"):
                Model.load(invalid)


class DataTest(unittest.TestCase):
    def test_original_unicode_offsets_and_clause_boundaries(self):
        row = annotate(
            "free lesson_room 📚 {date:завтра} {subject:матан} в {room:305-й}, "
            "| note запиши {note:задачи 5 и 6}"
        )
        actions = decode(row.tokens, row.intents, row.tags)
        self.assertEqual([a["intent"] for a in actions], ["lesson_room", "note"])
        slots = [[row.text[s["start"] : s["end"]] for s in a["slots"]] for a in actions]
        self.assertEqual(slots, [["завтра", "матан", "305-й"], ["задачи 5 и 6"]])
        self.assertEqual(actions[0]["slots"][0]["start"], 2)

    def test_split_and_augmentation(self):
        train, dev = dataset()
        self.assertEqual((train, dev), dataset())
        self.assertGreater(len(train), len(dev))
        self.assertGreater(len(examples()), 0)
        self.assertFalse({x.text.casefold() for x in train} & {x.text.casefold() for x in dev})
        for item in train + dev:
            self.assertEqual(item.tokens, tokenize(item.text))
            self.assertEqual(len(item.tokens), len(item.tags))
            self.assertEqual(len(item.tokens), len(item.intents))

    def test_reject_invalid_examples_and_requests(self):
        for line in ("free unknown {password:test}", "free drop test", "setup schedule {group:1}б"):
            with self.assertRaises(ValueError):
                annotate(line)
        model = Model({}, {})
        for payload in (
            None,
            {},
            {"text": " "},
            {"text": 4},
            {"text": "а" * 1025},
            {"text": "а " * 97},
            {"text": "да", "profile": {}},
            {"text": "да", "context": "admin"},
        ):
            with self.assertRaises(ValueError):
                parse_request(model, payload)
