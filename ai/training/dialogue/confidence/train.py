import argparse
import json
from pathlib import Path
from time import perf_counter

import numpy as np

from ai.dialogue.confidence import Judge, forward, initialize, sigmoid
from ai.model.network import Adam, softmax
from ai.runtime import Model
from ai.training.corpus import DATA
from ai.training.metadata import digest


def calibration(scores, correct):
    scores = np.asarray(scores, dtype=float)
    correct = np.asarray(correct, dtype=float)
    if len(scores) != len(correct) or len(scores) == 0:
        raise ValueError("unpaired or empty scores")
    bins = []
    error = 0.0
    for i in range(10):
        ix = np.minimum((scores * 10).astype(int), 9) == i
        if ix.any():
            p, hit = float(scores[ix].mean()), float(correct[ix].mean())
            bins.append(dict(lower=i / 10, count=int(ix.sum()), confidence=p, accuracy=hit))
            error += abs(p - hit) * ix.mean()
    return dict(
        count=len(scores),
        brier=float(np.mean((scores - correct) ** 2)),
        ece=float(error),
        mean=float(scores.mean()),
        accuracy=float(correct.mean()),
        bins=bins,
    )


def gradients(params, x, y, rng):
    masked = x * (rng.random(x.shape, dtype=np.float32) >= 0.12) / 0.88
    logits, hidden = forward(params, masked)
    delta = np.empty_like(logits)
    delta[:, 0] = (sigmoid(logits[:, 0]) - y[:, 0]) * y[:, 2] / max(1, y[:, 2].sum())
    delta[:, 1:] = softmax(logits[:, 1:])
    delta[np.arange(len(y)), y[:, 1].astype(int) + 1] -= 1
    delta[:, 1:] /= len(y)
    local = (delta @ params["output"].T) * (1 - hidden**2)
    return dict(
        input=masked.T @ local, bias=local.sum(axis=0), output=hidden.T @ delta, offset=delta.sum(axis=0)
    )


def scale(logits, labels):
    if not len(labels) or not np.any(labels) or np.all(labels):
        raise ValueError("calibration needs positive and negative outcomes")
    x = np.column_stack((logits, np.ones(len(labels))))
    par = np.array([1.0, 0.0])
    for _ in range(30):
        p = sigmoid(x @ par)
        slope = x.T @ (p - labels) + 0.1 * par
        hessian = (x.T * (p * (1 - p))) @ x + 0.1 * np.eye(2)
        step = np.linalg.solve(hessian, slope)
        par -= step / max(1.0, np.abs(step).max())
        par[0] = max(0.01, par[0])
        if np.linalg.norm(step) < 1.0e-6:
            break
    return par


def select_policy(trust, probabilities, y):
    route = probabilities.argmax(axis=1)
    confidence = probabilities.max(axis=1)
    eligible = (y[:, 2] == 1) & (route >= 2)
    best = None
    for limit in (0.2, 0.35, 0.5, 0.65):
        for threshold in (0.75, 0.82, 0.9, 0.95):
            ask = eligible & (trust <= limit) & (confidence >= threshold)
            useful = int((ask & (route == y[:, 1])).sum())
            extra = int(ask.sum()) - useful
            rank = (useful - 3 * extra, -extra, threshold, -limit)
            if best is None or rank > best[0]:
                best = rank, limit, threshold
    return best[1:]


def fit(arrays, vocab, seed, epochs):
    rng = np.random.default_rng(seed)
    x, y = arrays["train_x"], arrays["train_y"]
    dev = arrays["dev_y"]
    ix = dev[:, 2] == 1
    if not ix.any():
        raise ValueError("missing direct predictions")
    params = initialize(len(vocab), rng)
    optimizer = Adam(params, rate=0.003)
    best = None
    for epoch in range(1, epochs + 1):
        order = rng.permutation(len(y))
        for start in range(0, len(y), 128):
            batch = order[start : start + 128]
            optimizer.update(params, gradients(params, x[batch], y[batch], rng))
        logits, _ = forward(params, arrays["dev_x"])
        scores = softmax(logits[:, 1:])
        brier = np.mean((sigmoid(logits[ix, 0]) - dev[ix, 0]) ** 2)
        loss = (
            brier
            - 0.25 * np.log(np.maximum(1.0e-8, scores[np.arange(len(dev)), dev[:, 1].astype(int)])).mean()
        )
        print(epoch, round(float(loss), 5), round(float(brier), 5), flush=True)
        if best is None or loss < best[0]:
            best = loss, epoch, {k: v.copy() for k, v in params.items()}
    _, selected, params = best
    cal = arrays["calibration_y"]
    raw, _ = forward(params, arrays["calibration_x"])
    mask = cal[:, 2] == 1
    slope, bias = scale(raw[mask, 0], cal[mask, 0])
    trust = sigmoid(raw[:, 0] * slope + bias)
    limit, threshold = select_policy(trust, softmax(raw[:, 1:]), cal)
    params["scale"][:] = [slope, bias, limit, threshold]
    logits, _ = forward(params, arrays["dev_x"])
    p = sigmoid(logits[ix, 0] * slope + bias)
    report = dict(
        epochs=epochs,
        selected_epoch=selected,
        answer_limit=limit,
        question_threshold=threshold,
        before=calibration(dev[ix, 3], dev[ix, 0]),
        after=calibration(p, dev[ix, 0]),
        routing_accuracy=float(np.mean(logits[:, 1:].argmax(axis=1) == dev[:, 1])),
    )
    return Judge(params, vocab), report


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--base", required=True, type=Path)
    parser.add_argument("--data", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--epochs", type=int, default=14)
    args = parser.parse_args()
    base = Model.load(args.base)
    if base.judge or not base.clarifier or args.out.exists() or args.epochs < 1:
        parser.error("expected a clarifier checkpoint, new directory and positive epoch count")
    start = perf_counter()
    with np.load(args.data, allow_pickle=False) as data:
        stats = json.loads(str(data["report"]))
        if stats["base"] != base.version:
            parser.error("dataset belongs to a different checkpoint")
        vocab = json.loads(str(data["vocab"]))
        arrays = {k: data[k] for k in data if k.endswith(("_x", "_y"))}
    judge, report = fit(arrays, vocab, stats["seed"], args.epochs)
    model = base.with_components(judge=judge)
    stats.update(
        stage="experimental",
        version=model.version,
        validation=report,
        code_hash=digest(DATA.parent.rglob("*.py")),
        trained=sum(v.size for v in judge.params.values()),
        training_seconds=round(perf_counter() - start, 2),
    )
    args.out.mkdir(parents=True)
    model.save(args.out / "model.npz")
    (args.out / "report.json").write_text(json.dumps(stats, indent=2) + "\n", encoding="utf-8")
    print(model.version, report["answer_limit"], report["question_threshold"])


if __name__ == "__main__":
    main()
