from ai.training.refine import assemble, validate

MIXTURES = ((0.0, 0.0), (0.25, 0.0), (0.5, 0.0), (0.25, 0.25), (0.5, 0.25), (0.0, 0.5))


def mix(anchor, base, companion, base_share, companion_share):
    if min(base_share, companion_share) < 0 or not base_share + companion_share <= 1:
        raise ValueError("invalid mixture")
    params = {name: p.copy() for name, p in anchor.params.items()}
    for key, p in params.items():
        if key in {"transitions", "slot_support", "slot_edges"}:
            continue
        if key != "embedding":
            p[:] = (
                (1 - base_share - companion_share) * p
                + base_share * base.params[key]
                + companion_share * companion.params[key]
            )
            continue
        for term, index in anchor.vocab.items():
            original = anchor.params[key][index]
            for share, source in ((base_share, base), (companion_share, companion)):
                if share and term in source.vocab:
                    p[index] += share * (source.params[key][source.vocab[term]] - original)
    return assemble(anchor, params, anchor.vocab)


def select(anchor, base, companion, dev):
    best = None
    for left, right in MIXTURES:
        candidate = mix(anchor, base, companion, left, right)
        score = validate(candidate, dev)
        rank = score["correct"], score["exact"], -score["brier"]
        if best is None or rank > best[0]:
            best = rank, candidate, score, [left, right, 1 - left - right]
    return best[1:]
