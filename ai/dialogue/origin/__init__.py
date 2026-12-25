import numpy as np

from ai.dialogue import tracking
from ai.model import features, network
from ai.schema import TAGS

FIELDS = (*tracking.FIELDS, "topic")
MODES = ("pass", "locate", "undo", "replace", "doubt")
SOURCES = ("none", "hint", "before", "explicit")
HEADS = {"track_field": FIELDS}


def initialize(size, rng):
    params = network.initialize(
        size, rng, width=32, hidden=32, questions=True, actions=MODES, extra_heads=HEADS
    )
    timeline = network.initialize(24, rng, width=16, hidden=16, actions=SOURCES)
    params.update({"timeline." + k: v for k, v in timeline.items()})
    return params


def timeline_params(params):
    return {key[9:]: value for key, value in params.items() if key.startswith("timeline.")}


def events(path, field, mode):
    shift = FIELDS.index(field)
    offset = ("locate", "undo", "replace").index(mode) * 8
    return [
        [1 + offset + ((v >> shift) & 1) + 2 * ((v >> (shift + 4)) & 1) + 4 * ((v >> (shift + 8)) & 1)]
        for v in path
    ]


class Origin(tracking.Tracker):
    def predict(self, tokens, history):
        x = features.batch([self.inputs(tokens, history)])
        (modes, slots, _, fields), _ = network.forward(self.params, x)
        p = modes[:, 0].mean(axis=0)
        mode = MODES[int(p.argmax())]
        field = FIELDS[int(fields[0].argmax())]
        score = float(min(p.max(), fields[0].max())) if mode != "pass" else float(p.max())
        values = [
            (t, TAGS[int(s.argmax())], float(s.max()))
            for t, s in zip(tokens, slots[:, 0], strict=True)
            if s.argmax()
        ]
        return mode, field, score, values

    def trace(self, path, field, mode):
        if not path:
            return 0, "none", 0.0
        x = features.batch([events(path, field, mode)])
        scores = network.forward(timeline_params(self.params), x)[0][0][:, 0]
        ranked = np.flatnonzero(scores.argmax(axis=1))
        if len(ranked) != 1:
            return 0, "none", float(scores[:, 0].min())
        index = int(ranked[0])
        return index + 1, SOURCES[int(scores[index].argmax())], float(scores[index].max())
