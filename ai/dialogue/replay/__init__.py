from ai.dialogue import tracking
from ai.model import features, network
from ai.schema import QUESTIONS, TAGS, decode

MODES = ("pass", "change", "clear", "retain", "ask")


def initialize(size, rng):
    return network.initialize(
        size, rng, width=32, hidden=32, questions=True, actions=MODES, extra_heads=tracking.HEADS
    )


class Replay(tracking.Tracker):
    def predict(self, tokens, history):
        inputs = features.batch([self.inputs(tokens, history)])
        scores, _ = network.forward(self.params, inputs)
        action, tags, questions = scores[:3]
        probs = action[:, 0].mean(axis=0)
        mode = MODES[int(probs.argmax())]
        fields = {
            name[6:]: tracking.SOURCES[int(head[0].argmax())]
            for name, head in zip(sorted(tracking.HEADS), scores[3:], strict=True)
        }
        topic = QUESTIONS[int(questions[0].argmax())]
        labels = [TAGS[i] for i in tags[:, 0].argmax(axis=1)]
        actions = decode(tokens, ["schedule"] * len(tokens), labels)
        score = probs.max()
        if mode not in ("pass", "ask"):
            score = min(score, tags.max(axis=2).min(), *(head.max() for head in scores[3:]))
        return mode, topic, fields, actions, float(score), float(questions.max())
