"""Scores the checker on every labelled case in evals/cases.json and saves the result.

    python -m evals.run v0      ->  evals/results/v0.json

Scores are computed by code against the labels; no model judges a model.
"""
import json
import sys
import time
from pathlib import Path

from dotenv import load_dotenv

from agent.check import run

ROOT = Path(__file__).resolve().parent.parent


def score(rows):
    expected = sum(len(r["expected_issues"]) for r in rows)
    flagged = sum(len(r["issues"]) for r in rows)
    hits = sum(len(set(r["expected_issues"]) & set(r["issues"])) for r in rows)
    clean = [r for r in rows if not r["expected_issues"]]
    return {
        "cases": len(rows),
        "verdict_accuracy": round(sum(r["verdict"] == r["expected_verdict"] for r in rows) / len(rows), 3),
        "issue_recall": round(hits / expected, 3) if expected else None,      # planted issues it found
        "issue_precision": round(hits / flagged, 3) if flagged else None,     # flags that were right
        "false_alarms_on_clean": f"{sum(bool(r['issues']) for r in clean)} of {len(clean)}",
        "errors": sum(r["verdict"].startswith("ERROR") for r in rows),
        "seconds_per_case": round(sum(r["seconds"] for r in rows) / len(rows), 1),
    }


def main(version):
    cases = json.loads((ROOT / "evals" / "cases.json").read_text(encoding="utf-8"))
    rows = []
    for case in cases:
        start = time.perf_counter()
        try:
            got = run(ROOT / "data" / "bundles" / case["bundle"])
            verdict, issues, messages = got["verdict"], sorted({i["code"] for i in got["issues"]}), [i["message"] for i in got["issues"]]
        except Exception as e:  # one broken case must not stop the run
            verdict, issues, messages = f"ERROR: {e}", [], []
        rows.append({"bundle": case["bundle"], "expected_verdict": case["verdict"], "verdict": verdict,
                     "expected_issues": sorted(case["issues"]), "issues": issues, "messages": messages,
                     "seconds": round(time.perf_counter() - start, 1)})
        print(f"{case['bundle']}: {verdict} {issues}  (expected {case['verdict']} {case['issues']})")
    summary = {"version": version, **score(rows)}
    out = ROOT / "evals" / "results" / f"{version}.json"
    out.parent.mkdir(exist_ok=True)
    out.write_text(json.dumps({"summary": summary, "cases": rows}, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    load_dotenv()
    main(sys.argv[1])
