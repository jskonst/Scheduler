import hashlib
import json
from pathlib import Path

import numpy as np

from ai import dialogue
from ai.dialogue import audit
from ai.dialogue import confidence as calibration
from ai.dialogue import doubts, focus, memory
from ai.dialogue import opening as opening_model
from ai.dialogue import origin, ranking, replay, review, selective
from ai.dialogue import subjects as subject_model
from ai.dialogue import switching as switch_model
from ai.dialogue import tracking, trajectory, transition
from ai.dialogue.grounding import Grounder
from ai.dialogue.planning import Planner
from ai.dialogue.shorthand import Shorthand
from ai.model import estimation, network, sequence, slot_chains
from ai.model.catalog import Ranker as CatalogRanker
from ai.schema import CONTEXTS, INTENTS, QUESTIONS, TAGS

PROTOCOL = 1


def _digest(params, vocab):
    digest = hashlib.sha256(json.dumps([PROTOCOL, vocab, INTENTS, TAGS], sort_keys=True).encode())
    if "question" in params:
        digest.update(json.dumps(QUESTIONS).encode())
    for name in sorted(params):
        digest.update(name.encode())
        digest.update(params[name].tobytes())
    return digest


def signature(model):
    digest = _digest(model.params, model.vocab)
    if model.conversation:
        digest.update(json.dumps(dialogue.MODES).encode())
        digest.update(_digest(model.conversation.params, model.conversation.vocab).hexdigest().encode())
    if model.recall:
        digest.update(json.dumps([memory.RELATIONS, dialogue.LIMIT]).encode())
        digest.update(_digest(model.recall.params, model.recall.vocab).hexdigest().encode())
    if model.recovery:
        digest.update(b"recovery")
        digest.update(_digest(model.recovery.params, model.recovery.vocab).hexdigest().encode())
    if model.clarifier:
        digest.update(json.dumps([doubts.MODES, dialogue.EVIDENCE]).encode())
        digest.update(_digest(model.clarifier.params, model.clarifier.vocab).hexdigest().encode())
    if model.judge:
        digest.update(json.dumps(calibration.LABELS).encode())
        digest.update(_digest(model.judge.params, model.judge.vocab).hexdigest().encode())
    if model.specialist:
        digest.update(json.dumps(focus.MODES).encode())
        digest.update(_digest(model.specialist.params, model.specialist.vocab).hexdigest().encode())
    if model.policy:
        digest.update(b"trajectory-v1")
        digest.update(_digest(model.policy.params, model.policy.vocab).hexdigest().encode())
    if model.tracker:
        digest.update(json.dumps([tracking.HEADS, tracking.MODES, tracking.FLAGS], sort_keys=True).encode())
        digest.update(_digest(model.tracker.params, model.tracker.vocab).hexdigest().encode())
    if model.ranker:
        digest.update(json.dumps(["ranking-v1", ranking.MODES, tracking.FIELDS, QUESTIONS]).encode())
        digest.update(_digest(model.ranker.params, model.ranker.vocab).hexdigest().encode())
    if model.transitions:
        digest.update(
            json.dumps(["transition-v1", transition.MODES, transition.HEADS], sort_keys=True).encode()
        )
        digest.update(_digest(model.transitions.params, model.transitions.vocab).hexdigest().encode())
    if model.selection:
        digest.update(json.dumps(["selective-v1", selective.MODES, selective.HEADS], sort_keys=True).encode())
        digest.update(_digest(model.selection.params, model.selection.vocab).hexdigest().encode())
    if model.reviewer:
        digest.update(
            json.dumps(["review-v1", review.MODES, review.KEYS, review.OPS, review.VERDICTS]).encode()
        )
        digest.update(_digest(model.reviewer.params, model.reviewer.vocab).hexdigest().encode())
    if model.locator:
        digest.update(json.dumps(["origin-v1", origin.MODES, origin.FIELDS, origin.SOURCES]).encode())
        digest.update(_digest(model.locator.params, model.locator.vocab).hexdigest().encode())
    if model.auditor:
        digest.update(
            json.dumps(["audit-v1", tracking.FIELDS, tracking.MODES, tracking.HEADS], sort_keys=True).encode()
        )
        digest.update(_digest(model.auditor.params, model.auditor.vocab).hexdigest().encode())
    if model.reviser:
        digest.update(json.dumps(["replay-v1", replay.MODES, tracking.HEADS], sort_keys=True).encode())
        digest.update(_digest(model.reviser.params, model.reviser.vocab).hexdigest().encode())
    if model.subjects:
        digest.update(json.dumps(["subjects-v1", replay.MODES, tracking.HEADS], sort_keys=True).encode())
        digest.update(_digest(model.subjects.params, model.subjects.vocab).hexdigest().encode())
    if model.catalog:
        digest.update(b"catalog-v1")
        digest.update(_digest(model.catalog.params, {}).hexdigest().encode())
    if model.opening:
        digest.update(b"opening-v1")
        digest.update(_digest(model.opening.params, model.opening.vocab).hexdigest().encode())
    if model.switching:
        digest.update(json.dumps(["switch-v1", replay.MODES, switch_model.HEADS], sort_keys=True).encode())
        digest.update(_digest(model.switching.params, model.switching.vocab).hexdigest().encode())
    if model.planner:
        digest.update(b"planner-v1")
        digest.update(_digest(model.planner.params, {}).hexdigest().encode())
    if model.grounder:
        digest.update(b"grounding-v1")
        digest.update(_digest(model.grounder.params, {}).hexdigest().encode())
    if model.shorthand:
        digest.update(b"shorthand-v1")
        digest.update(_digest(model.shorthand.params, {}).hexdigest().encode())
    if model.reader:
        digest.update(b"dialogue-reader-v2")
        digest.update(_digest(model.reader.params, model.reader.vocab).hexdigest().encode())
    if model.resumer:
        digest.update(b"topic-resume-v1")
        digest.update(_digest(model.resumer.params, model.resumer.vocab).hexdigest().encode())
    if model.calibration_weights is not None:
        digest.update(b"parse-reliability-v1")
        digest.update(model.calibration_weights.tobytes())
    if model.anchor:
        digest.update(b"retention-anchor-v1")
        digest.update(_digest(model.anchor.params, model.anchor.vocab).hexdigest().encode())
    if model.implicit:
        digest.update(b"implicit-reference-v1")
        digest.update(_digest(model.implicit.params, model.implicit.vocab).hexdigest().encode())
    if model.estimator is not None:
        digest.update(b"standalone-estimator-v2")
        digest.update(model.estimator.weights.tobytes())
    return digest.hexdigest()


def read_weights(data, prefix=""):
    vocab = json.loads(str(data[prefix + "vocab"]))
    if (
        not isinstance(vocab, dict)
        or not all(type(v) is int for v in vocab.values())
        or set(vocab.values()) != set(range(1, len(vocab) + 1))
        or prefix != "judge."
        and not all("context:" + c in vocab for c in CONTEXTS)
    ):
        raise ValueError("invalid vocabulary")
    rng = np.random.default_rng(0)
    if prefix == "reader.":
        expected = network.initialize(len(vocab), rng, questions=True)
        expected.update(sequence.estimate([]))
    elif prefix == "switching.":
        if not switch_model.vocabulary([]).keys() <= vocab.keys():
            raise ValueError("invalid switching vocabulary")
        expected = switch_model.initialize(len(vocab), rng)
    elif prefix in ("opening.", "resume."):
        if not opening_model.vocabulary([]).keys() <= vocab.keys():
            raise ValueError("invalid opening vocabulary")
        expected = opening_model.initialize(len(vocab), rng)
    elif prefix == "subjects.":
        if not subject_model.terms([]).keys() <= vocab.keys():
            raise ValueError("invalid subjects vocabulary")
        expected = replay.initialize(len(vocab), rng)
    elif prefix == "judge.":
        expected = calibration.initialize(len(vocab), rng)
    elif prefix in (
        "tracker.",
        "ranker.",
        "transition.",
        "selective.",
        "review.",
        "origin.",
        "audit.",
        "replay.",
    ):
        if not tracking.terms([]).keys() <= vocab.keys():
            raise ValueError("invalid tracker vocabulary")
        branch = {
            "ranker.": ranking,
            "tracker.": tracking,
            "transition.": transition,
            "selective.": selective,
            "review.": review,
            "origin.": origin,
            "audit.": audit,
            "replay.": replay,
        }[prefix]
        expected = branch.initialize(len(vocab), rng)
    elif prefix in ("focus.", "trajectory."):
        if prefix == "trajectory.":
            required = dialogue.vocabulary([])
            trajectory.extend_vocabulary(required)
            if not required.keys() <= vocab.keys():
                raise ValueError("invalid trajectory vocabulary")
        expected = focus.initialize(len(vocab), rng)
    elif prefix == "clarifier.":
        if not all("fact:" + code in vocab for code in dialogue.EVIDENCE):
            raise ValueError("invalid evidence vocabulary")
        expected = doubts.initialize(len(vocab), rng)
    elif prefix == "anchor.":
        expected = network.initialize(
            len(vocab), rng, questions=True, extra_heads={"track_clause": (*INTENTS, "combined")}
        )
        expected.update(sequence.estimate([]))
        expected["slot_edges"] = np.empty(slot_chains.SHAPE, dtype=np.float32)
    elif prefix:
        init = memory.initialize if prefix in ("memory.", "recovery.", "implicit.") else dialogue.initialize
        expected = init(len(vocab), rng)
    else:
        heads = {"track_clause": (*INTENTS, "combined")} if "track_clause" in data else None
        expected = network.initialize(len(vocab), rng, questions="question" in data, extra_heads=heads)
        if "transitions" in data or "slot_support" in data:
            if "transitions" not in data or "slot_support" not in data:
                raise ValueError("incomplete sequence parameters")
            expected.update(sequence.estimate([]))
            if "slot_edges" in data:
                expected["slot_edges"] = np.empty(slot_chains.SHAPE, dtype=np.float32)
    params = {name: data[prefix + name] for name in expected}
    for name, value in params.items():
        if value.shape != expected[name].shape or value.dtype != np.float32 or not np.isfinite(value).all():
            raise ValueError(f"invalid model parameter: {name}")
    if "transitions" in params:
        p, allowed = params["transitions"], params["slot_support"]
        if (
            np.any(p <= 0)
            or not np.allclose(p.sum(axis=1), 1)
            or not np.isin(allowed, [0, 1]).all()
            or not allowed[:, 0].all()
        ):
            raise ValueError("invalid sequence parameters")
    if "slot_edges" in params:
        edges = params["slot_edges"]
        allowed = slot_chains.legal()
        if np.any(edges[:, ~allowed] != 0) or np.any(edges[:, allowed] < 0.1) or np.any(edges > 4):
            raise ValueError("invalid slot edges")
    return params, vocab


VOCABULARY_COMPONENTS = {
    "conversation": ("dialogue.", dialogue.Dialogue),
    "recall": ("memory.", memory.Memory),
    "recovery": ("recovery.", memory.Memory),
    "clarifier": ("clarifier.", doubts.Clarifier),
    "judge": ("judge.", calibration.Judge),
    "specialist": ("focus.", focus.Focus),
    "policy": ("trajectory.", trajectory.Trajectory),
    "tracker": ("tracker.", tracking.Tracker),
    "ranker": ("ranker.", ranking.Ranker),
    "transitions": ("transition.", transition.Transition),
    "selection": ("selective.", selective.Selective),
    "reviewer": ("review.", review.Review),
    "locator": ("origin.", origin.Origin),
    "auditor": ("audit.", audit.Audit),
    "reviser": ("replay.", replay.Replay),
    "subjects": ("subjects.", subject_model.Subjects),
    "opening": ("opening.", opening_model.Opening),
    "switching": ("switching.", switch_model.Switching),
    "resumer": ("resume.", opening_model.Opening),
    "implicit": ("implicit.", memory.Memory),
}
RANKERS = {"catalog": CatalogRanker, "planner": Planner, "grounder": Grounder, "shorthand": Shorthand}


def save(model, path):
    weights = dict(model.params)
    if model.estimator is not None:
        weights["estimator"] = model.estimator.weights
    if model.calibration_weights is not None:
        weights["calibration_weights"] = model.calibration_weights
    for name in RANKERS:
        branch = getattr(model, name)
        if branch:
            weights.update({f"{name}.{k}": v for k, v in branch.params.items()})
    for name, (prefix, _) in _components(type(model)).items():
        branch = getattr(model, name)
        if branch:
            weights[prefix + "vocab"] = json.dumps(branch.vocab)
            weights.update({prefix + k: v for k, v in branch.params.items()})
    with Path(path).open("xb") as file:
        np.savez_compressed(file, **weights, vocab=json.dumps(model.vocab), version=model.version)


def _components(model_type):
    return {**VOCABULARY_COMPONENTS, "reader": ("reader.", model_type), "anchor": ("anchor.", model_type)}


def load(path, model_type):
    with np.load(path, allow_pickle=False) as data:
        components = {}
        for name, (prefix, cls) in _components(model_type).items():
            if prefix + "vocab" in data:
                components[name] = cls(*read_weights(data, prefix))
        for name, cls in RANKERS.items():
            prefix = name + "."
            params = {k.removeprefix(prefix): data[k] for k in data.files if k.startswith(prefix)}
            if params:
                components[name] = cls(params)
        if "estimator" in data:
            components["estimator"] = estimation.Estimator(data["estimator"])
        model = model_type(
            *read_weights(data), calibration_weights=data.get("calibration_weights"), **components
        )
        if model.version != str(data["version"]):
            raise ValueError("model version mismatch")
        return model
