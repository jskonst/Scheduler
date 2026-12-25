import json
import math
import random

import numpy as np

from ai.model.estimation import PRIOR, Estimator, features
from ai.schema import WRITE_INTENTS, decode
from ai.training.corpus import (
    DATA,
    annotate,
    augment,
    check_splits,
    evaluation_sets,
    held_dialogues,
    lines,
    normalized,
    training_lines,
)


def _samples(name, seed, variants):
    templates = lines(f"calibration/{name}.txt")
    check_splits(
        {
            "training": training_lines(),
            "validation": lines("dev.txt"),
            "calibration": templates,
            "tests": [line for rows in evaluation_sets().values() for _, line in rows],
        }
    )
    rng = random.Random(seed)
    values = json.loads((DATA / "values.json").read_text(encoding="utf-8"))
    blocked = held_dialogues()
    samples = {}
    for line in templates:
        for i in range(variants):
            example = annotate(line, {k: rng.choice(v) for k, v in values.items()})
            row = augment(example, rng, i)
            key = normalized(row.text)
            if key not in blocked:
                samples[key] = row
    return list(samples.values())


def retention_samples(seed=3613):
    return _samples("retention", seed, 8)


def implicit_samples(seed=3701):
    return _samples("implicit", seed, 7)


def fit_retention(model, rows):
    if model.calibration_weights is not None:
        raise ValueError("calibration must use raw predictions")
    observations = []
    for row in rows:
        result = model.parse(row.text, row.context)
        correct = result["actions"] == decode(row.tokens, row.intents, row.tags)
        if row.question:
            correct &= result.get("question") == row.question
        limit = result.get("question_confidence", 0.0) if row.question else 1.0
        write = any(a["intent"] in WRITE_INTENTS for a in result["actions"])
        observations.append((result["confidence"], limit, float(correct), write))
    if not observations:
        raise ValueError("empty calibration dataset")
    raw, cap, target, writes = np.array(observations).T
    pivot = math.log(0.7 / 0.3)
    weights = np.ones(2, dtype=np.float32)
    adjusted = raw.copy()
    for i, mask in enumerate(((raw > 0) & (raw < 0.7), (raw > 0.7) & (raw < 1))):
        values = raw[mask]
        if not len(values):
            continue
        odds = np.log(values / (1 - values)) - pivot
        best = None
        for slope in np.linspace(0.25, 1.75, 61):
            predicted = 1 / (1 + np.exp(-pivot - slope * odds))
            predicted = np.where(writes[mask], np.minimum(values, predicted), predicted)
            loss = np.mean((np.minimum(predicted, cap[mask]) - target[mask]) ** 2)
            objective = loss + 0.08 * (slope - 1) ** 2
            if best is None or objective < best[0]:
                best = objective, slope, predicted
        weights[i] = best[1]
        adjusted[mask] = best[2]
    return weights, dict(
        count=len(rows),
        exact=int(target.sum()),
        raw_brier=float(np.mean((np.minimum(raw, cap) - target) ** 2)),
        fitted_brier=float(np.mean((np.minimum(adjusted, cap) - target) ** 2)),
    )


def _sigmoid(scores):
    return np.exp(-np.logaddexp(0.0, -scores))


def optimize(x, labels, strength=12.0):
    def objective(weights):
        logits = x @ weights
        loss = np.sum(np.logaddexp(0.0, logits) - labels * logits)
        return loss + strength * np.sum((weights - PRIOR) ** 2) / 2

    weights = PRIOR.copy()
    for _ in range(32):
        p = _sigmoid(x @ weights)
        gradient = x.T @ (p - labels) + strength * (weights - PRIOR)
        hessian = (x.T * (p * (1 - p))) @ x + strength * np.eye(x.shape[1])
        step = np.linalg.solve(hessian, gradient)
        if weights[1] - step[1] < 0.05:
            fixed = weights[1] - 0.05
            reduced = gradient - hessian[:, 1] * fixed
            reduced[1] = fixed
            hessian[:, 1] = hessian[1, :] = 0.0
            hessian[1, 1] = 1.0
            step = np.linalg.solve(hessian, reduced)
        if np.max(np.abs(step)) < 1e-8:
            break
        loss = objective(weights)
        for _ in range(24):
            candidate = weights - step
            if objective(candidate) < loss:
                weights = candidate
                break
            step *= 0.5
        else:
            break
    return weights.astype(np.float32)


def fit_implicit(model, rows):
    if model.calibration_weights is not None or model.estimator is not None or not model.anchor:
        raise ValueError("fit on an uncalibrated model with an anchor")
    observations = []
    for row in rows:
        result, prior, tokens = model.standalone(row.text, row.context)
        expected = decode(row.tokens, row.intents, row.tags)
        correct = result["actions"] == expected and (
            not row.question or result.get("question") == row.question
        )
        observations.append(
            (features(result, prior, tokens, model.vocab), int(correct), result["confidence"])
        )
    if not observations:
        raise ValueError("empty calibration dataset")
    x, y, raw = map(np.array, zip(*observations))
    weights = optimize(x, y)
    predicted = _sigmoid(x @ weights)
    return Estimator(weights), dict(
        count=len(y),
        exact=int(y.sum()),
        raw_brier=float(np.mean((raw - y) ** 2)),
        fitted_brier=float(np.mean((predicted - y) ** 2)),
    )
