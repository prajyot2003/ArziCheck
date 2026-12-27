"""Scores the checker on every labelled case in evals/cases.json and saves the result.

    python -m evals.run v1      ->  evals/results/v1.json

One case takes 2 to 6 model requests, so a full run can need more than a free tier allows in a day. Every reply is saved
in evals/results/replies.jsonl as it arrives. If the run stops, the same command carries on from there. A later version
asks the model again only where its prompt, schema, model or document has changed; the rules always run afresh.

Scores are computed by code against the labels; no model judges a model.
"""
import hashlib
import json
import sys
import time
from collections import Counter
from pathlib import Path
from types import SimpleNamespace

from dotenv import load_dotenv
from openai import RateLimitError

from agent import extract
from agent.check import run

ROOT = Path(__file__).resolve().parent.parent
RESULTS = ROOT / "evals" / "results"


class SavedReplies:
    """Stands in for the model client in agent/extract.py: replays a saved reply, or asks the model and saves the reply."""

    def __init__(self, real_client):
        self.real_client = real_client
        self.file = RESULTS / "replies.jsonl"
        lines = self.file.read_text(encoding="utf-8").splitlines() if self.file.exists() else []
        self.saved = {r["request"]: r for r in map(json.loads, lines)}
        self.times_asked = Counter()
        self.seconds = 0  # how long the requests took when first made, including any wait for a per-minute limit
        self.chat = self.completions = self  # so that client().chat.completions.create(...) ends up in create

    def create(self, **request):
        key = hashlib.sha256(json.dumps(request, sort_keys=True).encode()).hexdigest()
        self.times_asked[key] += 1  # extract_fields asks again when a reply doesn't fit the schema; that is a second reply
        key = f"{key}-{self.times_asked[key]}"
        usage = None  # stays empty for a replay, so its tokens are not logged twice
        if key not in self.saved:
            start = time.perf_counter()
            # More retries than the app: the client waits as long as a per-minute limit asks it to, then tries again.
            resp = self.real_client().with_options(max_retries=5).chat.completions.create(**request)
            usage = resp.usage
            self.saved[key] = {"request": key, "reply": resp.choices[0].message.content,
                               "seconds": round(time.perf_counter() - start, 1)}
            with self.file.open("a", encoding="utf-8") as f:
                f.write(json.dumps(self.saved[key], ensure_ascii=False) + "\n")
        self.seconds += self.saved[key]["seconds"]
        message = SimpleNamespace(content=self.saved[key]["reply"])
        return SimpleNamespace(choices=[SimpleNamespace(message=message)], usage=usage)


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
    RESULTS.mkdir(exist_ok=True)
    replies = SavedReplies(extract.client)
    extract.client = lambda: replies
    rows = []
    for case in cases:
        replies.seconds = 0
        try:
            got = run(ROOT / "data" / "bundles" / case["bundle"])
            verdict, issues, messages = got["verdict"], sorted({i["code"] for i in got["issues"]}), [i["message"] for i in got["issues"]]
        except RateLimitError as e:  # still limited after the retries, so the day's quota is used up. No score from part of the cases.
            sys.exit(f"Stopped at the model's rate limit with {len(rows)} of {len(cases)} cases done. The replies so far are saved. "
                     f"Run the same command again when the limit resets.\n{e}")
        except Exception as e:  # one broken case must not stop the run
            verdict, issues, messages = f"ERROR: {e}", [], []
        rows.append({"bundle": case["bundle"], "expected_verdict": case["verdict"], "verdict": verdict,
                     "expected_issues": sorted(case["issues"]), "issues": issues, "messages": messages,
                     "seconds": round(replies.seconds, 1)})
        print(f"{case['bundle']}: {verdict} {issues}  (expected {case['verdict']} {case['issues']})")
    summary = {"version": version, **score(rows)}
    (RESULTS / f"{version}.json").write_text(json.dumps({"summary": summary, "cases": rows}, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    load_dotenv()
    main(sys.argv[1])
