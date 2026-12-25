import json
import subprocess
from collections import Counter
from contextlib import contextmanager

from ai.dialogue import History
from ai.training.dialogue.replay.data import State


@contextmanager
def bridge(binary=None):
    cmd = [str(binary)] if binary else ["go", "run", "-buildvcs=false", "./cmd/ai-replay"]
    with subprocess.Popen(
        cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, encoding="utf-8", bufsize=1
    ) as proc:
        try:
            yield proc
        finally:
            proc.stdin.close()
            if proc.wait(timeout=15):
                raise RuntimeError("dialogue simulator failed")


def history(data):
    return History(**{k: tuple(v) if isinstance(v, list) else v for k, v in data.items()})


def play(proc, model, chain, *, outcomes=None):
    def send(payload):
        proc.stdin.write(json.dumps(payload, ensure_ascii=False) + "\n")

    send([turn.example.text for turn in chain])
    for turn in chain:
        h = None
        row = json.loads(proc.stdout.readline())
        if "text" in row:
            if row["text"] != turn.example.text.strip():
                raise RuntimeError("unexpected turn")
            h = history(row.get("history", {}))
            result = model.parse(row["text"], history=h if h.last else None)
            send(result)
            row = json.loads(proc.stdout.readline())
        if outcomes is not None:
            outcomes.append(row)
        query = row["Query"]
        q = query["Question"]
        actual = State(query["Group"], query["Offset"], q.get("Subject", ""), q["Kind"] or "day")
        if turn.mode == "ask":
            match = not row["Resolved"] and query["Pending"] == "review"
        elif turn.mode == "pass":
            match = True
        else:
            match = row["Resolved"] and turn.expected == actual
        yield h, match


def replay(proc, model, chains, prior=None):
    stats = Counter()
    seen = []
    for i, chain in enumerate(chains):
        failed = False
        previous = False
        log = []
        for j, (h, match) in enumerate(play(proc, model, chain)):
            log.append((h, match))
            if chain[j].mode == "pass":
                continue
            stats["turns"] += 1
            stats["correct"] += match
            stats["opening"] += not j and match
            stats["after_error"] += previous
            stats["recovered"] += previous and match
            stats["consecutive"] += previous and not match
            if prior is not None:
                before = prior[i][j][1]
                stats["fixed"] += match and not before
                stats["lost"] += before and not match
            failed |= not match
            previous = not match
        seen.append(log)
        stats["complete"] += not failed
        stats["chains"] += 1
    return seen, dict(stats)
