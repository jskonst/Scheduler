import argparse
import json
from dataclasses import asdict
from pathlib import Path

from ai.runtime import Model
from ai.training.corpus import bank, normalized
from ai.training.dialogue.replay import data as replay_data
from ai.training.dialogue.replay.engine import bridge, play
from ai.training.dialogue.subjects import data

NAMES = (
    ("логистика", "логистике", "логистику", "логистики"),
    ("фотоника", "фотонике", "фотонику", "фотоники"),
    ("генетика", "генетике", "генетику", "генетики"),
    ("урбанистика", "урбанистике", "урбанистику", "урбанистики"),
    (
        "сопротивление материалов",
        "сопротивлению материалов",
        "сопротивление материалов",
        "сопротивления материалов",
    ),
    ("органическая химия", "органической химии", "органическую химию", "органической химии"),
    ("астрономия", "астрономии", "астрономию", "астрономии"),
    (
        "архитектура компьютеров",
        "архитектуре компьютеров",
        "архитектуру компьютеров",
        "архитектуры компьютеров",
    ),
    (
        "планирование и организация производства",
        "планированию и организации производства",
        "планирование и организацию производства",
        "планирования и организации производства",
    ),
    (
        "основы научных исследований",
        "основам научных исследований",
        "основы научных исследований",
        "основ научных исследований",
    ),
    ("сети и системы связи", "сетям и системам связи", "сети и системы связи", "сетей и систем связи"),
    (
        "теория вероятностей и математическая статистика",
        "теории вероятностей и математической статистике",
        "теорию вероятностей и математическую статистику",
        "теории вероятностей и математической статистики",
    ),
)


def holdout(count):
    banned = data.held_out()
    for build, args in [(replay_data.build, (2619, 3600, 96)), (data.build, (2719, 2800, 160))]:
        for sample in build(*args):
            banned.update(normalized(t.example.text) for chain in sample for t in chain)
    return data.chains(271903, count, banned, bank("subjects/subjects_check"), NAMES)


def evaluate(proc, model, chains):
    results = []
    for chain in chains:
        outcomes = []
        log = list(play(proc, model, chain, outcomes=outcomes))
        rows = []
        for i, (t, (_, ok), result) in enumerate(zip(chain, log, outcomes, strict=True)):
            if t.mode == "pass":
                continue
            subject = result["Resolved"] and result["Query"]["Question"]["Subject"] == t.expected.subject
            rows.append(
                dict(
                    text=t.example.text,
                    mode=t.mode,
                    state=asdict(t.expected),
                    got=result,
                    ok=ok,
                    subject=None if t.mode == "ask" else subject,
                    index=i,
                )
            )
        results.append(rows)
    return results


def metrics(chains):
    rows = [t for chain in chains for t in chain]

    def count(field, predicate):
        sample = [t for t in rows if predicate(t)]
        return [sum(t[field] for t in sample), len(sample)]

    failed = sum(not r["ok"] for r in rows)
    repeated = sum(not a["ok"] and not b["ok"] for c in chains for a, b in zip(c, c[1:]))
    return dict(
        total=[len(rows) - failed, len(rows)],
        chains=len(chains),
        complete=sum(all(t["ok"] for t in c) for c in chains),
        initial_error=failed - repeated,
        repeat=repeated,
        openings=count("ok", lambda t: t["index"] == 0),
        opening_subject=count("subject", lambda t: t["index"] == 0),
        change=count("subject", lambda t: t["mode"] == "change"),
        compound=count("subject", lambda t: t["mode"] == "change" and " " in t["state"]["subject"]),
        keep=count("subject", lambda t: t["mode"] == "retain"),
        later=count("subject", lambda t: t["mode"] == "retain" and t["index"] >= 8),
        clear=count("subject", lambda t: t["mode"] == "clear"),
        ask=count("ok", lambda t: t["mode"] == "ask"),
    )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--baseline", type=Path, required=True)
    parser.add_argument("--candidate", type=Path, required=True)
    parser.add_argument("--bridge", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--count", type=int, default=96)
    args = parser.parse_args()
    if args.count < 1 or args.out.exists():
        parser.error("invalid output or count")
    chains = holdout(args.count)
    old, new = Model.load(args.baseline), Model.load(args.candidate)
    with bridge(args.bridge) as proc:
        a = evaluate(proc, old, chains)
        b = evaluate(proc, new, chains)
    pairs = [(u, v) for x, y in zip(a, b, strict=True) for u, v in zip(x, y, strict=True)]
    score = dict(
        baseline=metrics(a),
        candidate=metrics(b),
        fixed=sum(not u["ok"] and v["ok"] for u, v in pairs),
        lost=sum(u["ok"] and not v["ok"] for u, v in pairs),
    )
    report = dict(versions=[old.version, new.version], metrics=score, baseline=a, candidate=b)
    with args.out.open("x", encoding="utf-8") as file:
        json.dump(report, file, ensure_ascii=False)
    print(score)


if __name__ == "__main__":
    main()
