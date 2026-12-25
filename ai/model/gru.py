import numpy as np


def weights(rng, inputs, hidden):
    return {
        "input": rng.normal(0, inputs**-0.5, (inputs, hidden * 3)),
        "state": rng.normal(0, hidden**-0.5, (hidden, hidden * 3)),
        "bias": np.zeros(hidden * 3),
    }


def forward(x, active, params):
    initial = x @ params["input"] + params["bias"]
    hidden = params["state"].shape[0]
    state = np.zeros((x.shape[1], hidden), dtype=x.dtype)
    output = np.empty((*x.shape[:2], hidden), dtype=x.dtype)
    cache = []
    for t, frame in enumerate(initial):
        recurrent = state @ params["state"]
        gates = frame[:, : 2 * hidden] + recurrent[:, : 2 * hidden]
        gates = 1 / (1 + np.exp(-np.clip(gates, -60, 60)))
        reset, keep = gates[:, :hidden], gates[:, hidden:]
        memory = recurrent[:, 2 * hidden :]
        candidate = np.tanh(frame[:, 2 * hidden :] + reset * memory)
        cache.append((state, reset, keep, memory, candidate))
        state = np.where(active[t], keep * state + (1 - keep) * candidate, state)
        output[t] = state
    return output, cache


def backward(x, active, params, cache, gradient):
    dstate = np.zeros_like(gradient[0])
    dx = np.empty_like(x)
    grads = {k: np.zeros_like(v) for k, v in params.items()}
    for t in reversed(range(len(cache))):
        state, reset, keep, memory, candidate = cache[t]
        total = gradient[t] + dstate
        dy = total * active[t]
        dc = dy * (1 - keep) * (1 - candidate**2)
        dr = dc * memory * reset * (1 - reset)
        dk = dy * (state - candidate) * keep * (1 - keep)
        frame = np.concatenate((dr, dk, dc), axis=-1)
        recurrent = np.concatenate((dr, dk, dc * reset), axis=-1)
        grads["input"] += x[t].T @ frame
        grads["state"] += state.T @ recurrent
        grads["bias"] += frame.sum(axis=0)
        dx[t] = frame @ params["input"].T
        dstate = total - dy * (1 - keep) + recurrent @ params["state"].T
    return dx, grads
