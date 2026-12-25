import numpy as np

from ai.model import features, network, sequence
from ai.schema import decode
from ai.training.core import clause_targets, encode_training, minibatches


def transfer(base, vocab, rng):
    params = network.initialize(len(vocab), rng, questions=True)
    for name in params:
        if name != "embedding":
            params[name][:] = base.params[name]
    for key, index in vocab.items():
        if key in base.vocab:
            params["embedding"][index] = base.params["embedding"][base.vocab[key]]
    if "track_clause" in base.params:
        params["track_clause"] = base.params["track_clause"].copy()
        params["track_clause.bias"] = base.params["track_clause.bias"].copy()
    else:
        params["track_clause"] = np.pad(params["action"], ((0, 0), (0, 1)))
        params["track_clause.bias"] = np.pad(params["action.bias"], (0, 1))
    return params


def assemble(base, params, vocab):
    return base.with_components(params=params, vocab=vocab)


def validate(model, examples):
    exact = confident = 0
    loss = 0.0
    for example in examples:
        result = model.parse(example.text, example.context)
        matches = result["actions"] == decode(example.tokens, example.intents, example.tags)
        confidence = result["confidence"]
        if example.question:
            matches &= result.get("question") == example.question
            confidence = min(confidence, result.get("question_confidence", 0))
        exact += matches
        confident += matches and confidence >= 0.7
        loss += (int(matches) - confidence) ** 2
    return dict(correct=confident, exact=exact, brier=loss / len(examples))


def mask_words(inputs, lexical, rng, probability):
    if not probability:
        return inputs
    result = inputs.copy()
    drop = rng.random(inputs.shape[:2]) < probability
    result[drop[:, :, None] & lexical[inputs]] = 0
    return result


def fit(base, train, dev, seed, epochs, batch_size, rate, word_dropout=0.0, retention=0.0):
    rng = np.random.default_rng(seed)
    vocab = features.vocabulary(train)
    params = transfer(base, vocab, rng)
    optimizer = network.Adam(params, rate=rate)
    labels = sequence.estimate(train)
    encoded = encode_training(vocab, train)
    lexical = np.zeros(len(vocab) + 1, dtype=bool)
    previous = np.zeros(len(vocab) + 1, dtype=np.int32)
    for key, index in vocab.items():
        lexical[index] = key.startswith("w:")
        previous[index] = base.vocab.get(key, 0)
    scores = []
    best = None
    mean = {}
    for epoch in range(1, epochs + 1):
        optimizer.rate = rate * (0.25 + 0.75 * (epochs - epoch) / max(1, epochs - 1))
        for inputs, targets in minibatches(encoded, rng, batch_size):
            targets.append(clause_targets(inputs, targets[0]))
            teacher = network.forward(base.params, previous[inputs])[0] if retention else None
            inputs = mask_words(inputs, lexical, rng, word_dropout)
            optimizer.update(
                params, network.gradients(params, inputs, targets, rng, teacher=teacher, retention=retention)
            )
        for name, value in params.items():
            if epoch == 1:
                mean[name] = value.copy()
            else:
                mean[name] += (value - mean[name]) / epoch
        candidate = assemble(base, {**mean, **labels}, vocab)
        score = validate(candidate, dev)
        scores.append(score)
        print(f"epoch {epoch}: {score}", flush=True)
        rank = (score["correct"], score["exact"], -score["brier"])
        if best is None or rank > best[0]:
            best = rank, epoch, {name: value.copy() for name, value in candidate.params.items()}
    return assemble(base, best[2], vocab), best[1], scores
