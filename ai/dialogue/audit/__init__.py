import numpy as np

from ai.dialogue import tracking
from ai.dialogue.origin import timeline_params
from ai.model import features, network


def initialize(size, rng):
    params = tracking.initialize(size, rng)
    net = network.initialize(16, rng, width=16, hidden=16, actions=("leave", "repair"))
    params.update({"timeline." + k: v for k, v in net.items()})
    return params


def events(path, field, keep):
    i = tracking.FIELDS.index(field)
    return [
        [1 + int(keep) * 8 + ((v >> i) & 1) + ((v >> (i + 4)) & 1) * 2 + ((v >> (i + 8)) & 1) * 4]
        for v in path
    ]


class Audit(tracking.Tracker):
    def trace(self, path, field, keep):
        if not path:
            return 0, 0.0
        x = features.batch([events(path, field, keep)])
        scores = network.forward(timeline_params(self.params), x)[0][0][:, 0, 1]
        hits = np.flatnonzero(scores > 0.5)
        if len(hits) != 1:
            return 0, 0.0
        return int(hits[0]) + 1, float(scores[hits[0]])
