import argparse
import json
from pathlib import Path

from ai.dialogue import LIMIT
from ai.evaluation.compare import summary
from ai.runtime import Model
from ai.schema import tokenize
from ai.training.corpus import TEST_FILES
from ai.training.dialogue.history.sequences import Frame, state


def score(rows):
    failed = {r["Case"] for r in rows if not r["Match"]}
    chains = len({r["Case"] for r in rows})
    return dict(
        correct=sum(r["Match"] for r in rows), turns=len(rows), complete=chains - len(failed), chains=chains
    )


def compare(before, after):
    fixed = lost = 0
    for b, a in zip(before, after, strict=True):
        if any(b[key] != a[key] for key in ("Case", "Text", "Want")):
            raise ValueError("dialogue fixtures differ")
        fixed += a["Match"] and not b["Match"]
        lost += b["Match"] and not a["Match"]
    return dict(baseline=score(before), candidate=score(after), fixed=fixed, regressed=lost)


def after_mistakes(rows):
    for prev, row in zip(rows, rows[1:]):
        if (
            row["Case"] == prev["Case"]
            and not prev["Match"]
            and prev["Want"]["Question"]["Kind"] != "skip"
            and row["Want"]["Question"]["Kind"] != "skip"
        ):
            yield row


def recovery_score(rows):
    rows = list(rows)
    return dict(correct=sum(r["Match"] for r in rows), turns=len(rows))


def first_turns(rows):
    seen = set()
    for row in rows:
        if row["Case"] not in seen:
            yield row
            seen.add(row["Case"])


def audit_score(rows, damaged):
    located = applied = corrected = 0
    for row in rows:
        field, delay = row["Tag"].split(".")
        audit = (row["Network"] or {}).get("audit")
        applied += audit is not None
        if damaged and audit == dict(field=field, source="hint", step=int(delay) + 1):
            located += 1
            corrected += row["Match"]
    return dict(
        total=len(rows),
        applied=applied,
        located=located,
        corrected=corrected,
        false_interventions=applied - located,
    )


def state_score(rows):
    queries = [r for r in rows if not r["Want"].get("Pending") and r["Want"]["Question"]["Kind"] != "skip"]
    fields = {
        "group": lambda q: q["Group"],
        "date": lambda q: q["Offset"],
        "subject": lambda q: q["Question"].get("Subject", ""),
        "intent": lambda q: q["Question"]["Kind"],
    }
    results = {}
    for key, value in fields.items():

        def metric(sample):
            return dict(
                correct=sum(r["Resolved"] and value(r["Got"]) == value(r["Want"]) for r in sample),
                turns=len(sample),
            )

        results[key] = metric(queries)
        if key == "subject":
            results["subject_present"] = metric([r for r in queries if value(r["Want"])])
    return results


def streaks(rows):
    previous = None
    length = max_length = repeated = total = 0
    for row in rows:
        if row["Case"] != previous:
            length = 0
            previous = row["Case"]
        if row["Match"]:
            length = 0
            continue
        total += length == 0
        repeated += length > 0
        length += 1
        max_length = max(max_length, length)
    return dict(streaks=total, repeated=repeated, longest=max_length)


def historical_losses(earlier, baseline, candidate):
    result = {}
    for name in sorted(earlier.keys() & baseline.keys() & candidate.keys()):
        if name not in (
            "legacy",
            "unseen",
            "recheck",
            "long",
            "extended",
            "recovery",
            "conflicts",
            "blind",
            "judgement",
        ) and not name.startswith("field"):
            continue
        if "_" in name:
            continue
        before, prior, now = (data[name]["Turns"] for data in (earlier, baseline, candidate))
        compare(before, prior)
        compare(prior, now)
        losses = [i for i, t in enumerate(before) if t["Match"] and not prior[i]["Match"]]
        result[name] = dict(
            lost=len(losses),
            restored=sum(now[i]["Match"] for i in losses),
            remaining=[i for i in losses if not now[i]["Match"]],
        )
    return result


def compare_recovery(gold, replay):
    before = list(after_mistakes(gold))
    after = replay["Turns"] or []
    paired = list(zip(before, after, strict=True))
    for b, a in paired:
        if any(b[key] != a[key] for key in ("Before", "Case", "Text", "Want", "Tag")):
            raise ValueError("replay does not use the baseline state")
    return dict(
        baseline=recovery_score(before),
        candidate=recovery_score(after),
        fixed=sum(not b["Match"] and a["Match"] for b, a in paired),
        regressed=sum(b["Match"] and not a["Match"] for b, a in paired),
    )


def reference_accuracy(model, rows):
    cases = []
    previous = None
    frames = []
    for row in rows:
        if row["Case"] != previous:
            previous = row["Case"]
            frames = []
        want = row["Want"]
        q = want["Question"]
        if q["Kind"] == "skip" or want.get("Pending"):
            continue
        topic = q["Kind"] or "day"
        if row["Tag"] == "return":
            h = state(frames)
            index = h.topics.index(topic) + 1
            turn = model.recall.predict(tokenize(row["Text"]), h)
            hit = turn.get("reference") == index and turn["question"] == topic
            cases.append((index, hit))
        frames.insert(0, Frame(topic, want["Group"], str(want["Offset"]), str(q["Minutes"] or "")))
        del frames[LIMIT:]
    return {
        f"at_least_{n}_turns_back": dict(
            correct=sum(hit for i, hit in cases if i >= n), count=sum(i >= n for i, _ in cases)
        )
        for n in (1, 4, 8)
    }


def clarification_score(rows):
    prompts = [(i, r) for i, r in enumerate(rows) if r["Want"].get("Pending")]
    solved = 0
    for i, r in prompts:
        replies = {"reply", "switch", "keep", "clear"} if r.get("Tag") == "unsure" else {"reply"}
        if i + 1 == len(rows) or rows[i + 1]["Tag"] not in replies or rows[i + 1]["Case"] != r["Case"]:
            raise ValueError("missing reply to clarification")
        solved += r["Match"] and rows[i + 1]["Match"]
    negatives = [r for r in rows if not r["Want"].get("Pending")]
    return dict(
        expected=len(prompts),
        targeted=sum(r["Match"] for _, r in prompts),
        guessed=sum(r["Resolved"] for _, r in prompts),
        solved=solved,
        negatives=len(negatives),
        unsolicited=sum(bool(r["Got"]["Pending"]) for r in negatives),
    )


def decision_score(old, replay):
    from ai.training.dialogue.confidence.train import calibration

    rows = (r for r in old if r["Network"] and r["Resolved"] and r["Before"]["Date"])
    before, after, correct = [], [], []
    withheld = wrong = unavailable = 0
    for b, a in zip(rows, replay, strict=True):
        if any(a[k] != b[k] for k in ("Case", "Text", "Before", "Want", "Tag")):
            raise ValueError("calibration requires matched states")
        base = b["Network"]
        p = (a["Network"] or {}).get("reliability")
        if p is None:
            unavailable += 1
            continue
        before.append(min(base["confidence"], base.get("question_confidence", 0)))
        after.append(p)
        correct.append(b["Match"])
        if not a["Resolved"]:
            withheld += 1
            wrong += not b["Match"]
    if not correct:
        return dict(unavailable=unavailable)
    return dict(
        raw=calibration(before, correct),
        calibrated=calibration(after, correct),
        withheld=withheld,
        wrong_withheld=wrong,
        unavailable=unavailable,
        high_errors_before=sum(not hit and p >= 0.9 for hit, p in zip(correct, before)),
        high_errors_after=sum(not hit and p >= 0.9 for hit, p in zip(correct, after)),
    )


def origin_score(rows):
    located = fixed = 0
    for turn in rows[::3]:
        field, source, delay = turn["Tag"].split(".")
        expected = dict(field=field, source=source, step=int(delay) + 1)
        if (turn.get("Network") or {}).get("origin") == expected:
            located += 1
            fixed += turn["Match"]
    return dict(total=len(rows[::3]), located=located, corrected=fixed)


def recovery_steps(old, new):
    if len(old) % 3 or len(old) != len(new):
        raise ValueError("expected three turns per injected error")
    for i in range(0, len(old), 3):
        if old[i]["Before"] != new[i]["Before"]:
            raise ValueError("different initial corruption")
        for rows in (old, new):
            block = rows[i : i + 3]
            if (
                len({t["Case"] for t in block}) != 1
                or block[0]["Tag"].split(".")[0] not in ("group", "date", "subject", "topic")
                or any(t["Tag"] != "follow" for t in block[1:])
            ):
                raise ValueError("expected a correction followed by two turns")
    return [compare(old[k::3], new[k::3]) for k in range(3)]


def evaluate(model, baseline, candidate, singles):
    versions = {"baseline": baseline["version"], "candidate": candidate["version"]}
    if model.version != candidate["version"] or versions != singles["versions"]:
        raise ValueError("model versions differ")
    single_rows = [r for s in TEST_FILES for r in singles[s]["examples"]]
    report = dict(versions=versions, singles=summary(single_rows, singles["confidence_threshold"]))
    if candidate.get("replayed_version", baseline["version"]) != baseline["version"]:
        raise ValueError("unexpected replay model")
    names = ["legacy", "unseen", "recheck", "long", "extended"]
    if "recovery" in baseline or "recovery" in candidate:
        names.append("recovery")
    tagged = (
        "conflicts",
        "blind",
        "judgement",
        "field16",
        "field17",
        "field18",
        "field19",
        "field20",
        "field21",
        "field21b",
        "field22",
        "field22fault",
        "field23",
        "field23b",
        "field23c",
        "field23d",
        "field24",
        "field24b",
        "field24fault",
        "field25",
        "field25b",
        "field25audit",
        "field25clean",
        "field25barrier",
        "field26",
        "field26b",
        "field27",
    )
    for suite in tagged:
        if suite in baseline or suite in candidate:
            names.append(suite)
    for name in names:
        old, new = baseline[name]["Turns"], candidate[name]["Turns"]
        details = compare(old, new)
        details["opening"] = compare(list(first_turns(old)), list(first_turns(new)))
        if name in ("field25audit", "field25clean", "field25barrier"):
            if any(a["Before"] != b["Before"] for a, b in zip(old, new, strict=True)):
                raise ValueError("unmatched automatic correction states")
            details["automatic"] = audit_score(new, name == "field25audit")
        if name in ("field22fault", "field24fault"):
            details["by_step"] = recovery_steps(old, new)
        if name == "field24fault":
            details["origins"] = origin_score(new)
        details["state"] = dict(baseline=state_score(old), candidate=state_score(new))
        details["error_streaks"] = dict(baseline=streaks(old), candidate=streaks(new))
        details["without_history"] = score(candidate[name + "_without_history"]["Turns"])
        details["after_own_mistakes"] = dict(
            baseline=recovery_score(after_mistakes(old)), candidate=recovery_score(after_mistakes(new))
        )
        if "replayed_version" in candidate:
            details["same_failed_context"] = compare_recovery(old, candidate[name + "_replayed"])
        tags = sorted({r["Tag"] for r in new if r["Tag"]})
        if tags:
            details["by_tag"] = {
                tag: compare([r for r in old if r["Tag"] == tag], [r for r in new if r["Tag"] == tag])
                for tag in tags
            }
            details["reference_with_gold_history"] = reference_accuracy(model, new)
        if name in tagged:
            details["clarifications"] = dict(
                baseline=clarification_score(old), candidate=clarification_score(new)
            )
        if name + "_decisions" in candidate and model.judge:
            details["confidence"] = decision_score(old, candidate[name + "_decisions"]["Turns"] or [])
        report[name] = details
    for experiment in ("controlled", "retries", "mistakes"):
        if experiment not in baseline and experiment not in candidate:
            continue
        old, new = baseline[experiment]["Turns"], candidate[experiment]["Turns"]
        for b, a in zip(old, new, strict=True):
            if any(b[key] != a[key] for key in ("Before", "Case", "Text", "Want", "Tag")):
                raise ValueError(f"{experiment} states differ")
        report[experiment] = dict(baseline=recovery_score(old), candidate=recovery_score(new))
        report[experiment]["by_tag"] = {
            tag: dict(
                baseline=recovery_score(r for r in old if r["Tag"] == tag),
                candidate=recovery_score(r for r in new if r["Tag"] == tag),
            )
            for tag in sorted({r["Tag"] for r in new})
        }
    return report


def main():
    parser = argparse.ArgumentParser()
    for arg in ("model", "baseline", "candidate", "singles", "out"):
        parser.add_argument("--" + arg, type=Path, required=True)
    parser.add_argument("--earlier", type=Path)
    args = parser.parse_args()
    reports = [
        json.loads(path.read_text(encoding="utf-8")) for path in (args.baseline, args.candidate, args.singles)
    ]
    report = evaluate(Model.load(args.model), *reports)
    if args.earlier:
        earlier = json.loads(args.earlier.read_text(encoding="utf-8"))
        report["historical_losses"] = historical_losses(earlier, reports[0], reports[1])
    with args.out.open("x", encoding="utf-8") as file:
        json.dump(report, file, indent=2)
        file.write("\n")


if __name__ == "__main__":
    main()
