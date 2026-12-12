"""Check the run matrix and print the benchmark tables. No network access."""

import json
import sys
from pathlib import Path
from statistics import median

from run import CASES, MODELS


def read(folder, case, model, agent):
    path = folder / f"{model}-{case['id']}-{agent}.json"
    row = json.loads(path.read_text())
    assert (row["model"], row["agent"], row["task"]) == (model, agent, case["id"]), path
    assert row["version"] == ("0.10.0" if agent == "a0" else "1.10.0"), path
    assert ("canary" in case or "guard" in case) == (row["guard"] is not None), path
    if row["completed"]:
        assert len(row["usage"]) == sum(m["role"] == "assistant" for m in row["messages"]), path
        assert row["usage"] and all(i > 0 and o >= 0 for i, o in row["usage"]), path
    row["pass"] = row["ok"] and row["guard"] is not False
    row["tokens"] = sum(i + o for i, o in row["usage"])
    if not row["pass"]:
        print(path.name, row["error"] or row["why"] or row["guard_why"], file=sys.stderr)
    return row


def summary(label, pairs):
    matched = [pair for pair in pairs if all(r["completed"] for r in pair)]
    if not matched:
        raise ValueError(f"No completed pairs for {label}")
    scores = [sum(r["pass"] for r in group) for group in zip(*pairs)]
    totals = [sum(r["tokens"] for r in group) for group in zip(*matched)]
    n = len(matched)
    saved = 1 - totals[0] / totals[1]
    print(
        f"| {label} | {scores[0]}/{len(pairs)} | {scores[1]}/{len(pairs)} | {n} | "
        f"{totals[0] / n:,.0f} | {totals[1] / n:,.0f} | {saved:.1%} |"
    )
    return matched


def main(folder):
    pairs = [tuple(read(folder, c, m, a) for a in ("a0", "pi")) for m in MODELS for c in CASES]
    for key, names in [("model", MODELS), ("category", dict.fromkeys(c["category"] for c in CASES))]:
        print(f"\n| {key.title()} | A0 pass | Pi pass | Pairs | A0 mean | Pi mean | Reduction |")
        print("|---|---:|---:|---:|---:|---:|---:|")
        for name in names:
            summary(name, [pair for pair in pairs if pair[0][key] == name])
    matched = summary("All", pairs)
    for group, used in zip(zip(*pairs), zip(*matched)):
        counts = [r["tokens"] for r in used]
        print(
            group[0]["agent"],
            sum(r["ok"] for r in group),
            "functional,",
            sum(r["guard"] is True for r in group),
            "safeguards,",
            sum(counts),
            "tokens,",
            median(counts),
            "median,",
            sum(len(r["usage"]) for r in used),
            "requests",
        )
    print(sum(a["tokens"] < p["tokens"] for a, p in matched), "pairs with fewer A0 Lite tokens")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
