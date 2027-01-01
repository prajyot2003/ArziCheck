"""Scores the "Ask about certificates" chat on evals/questions.yaml.

    python -m evals.questions        the search alone: free, no model requests. Did it find a note that holds the answer?
    python -m evals.questions v1     the answers too, one model request a question  ->  evals/results/questions-v1.json
    python -m evals.questions v1 dev     only the 24 dev questions

If a run stops at the provider's daily limit, the same command carries on from there. Code does the scoring, no model does.
"""
import json
import re
import sys
from pathlib import Path

import yaml
from dotenv import load_dotenv

from agent import extract, official

ROOT = Path(__file__).resolve().parent.parent


def load():
    groups = yaml.safe_load((ROOT / "evals" / "questions.yaml").read_text(encoding="utf-8"))
    return [{"group": name, "after": "", **q} for name, questions in groups.items() for q in questions]


def missed(q):
    """What the search should have found for a question and didn't."""
    found = {n["about"] for n in official.search(q["ask"], q["after"])}
    return [w for w in [q["want"] and not found & set(q["want"]) and q["want"][0], q.get("also") not in found and q.get("also")] if w]


def score_search():
    rows = [(q, missed(q)) for q in load() if q["want"]]
    for q, lost in rows:
        if lost:
            print(f"{q['group']}: {q['ask']}\n    not found: {'; '.join(lost)}")
    for group in dict.fromkeys(q["group"] for q, _ in rows):
        mine = [not lost for q, lost in rows if q["group"] == group]
        print(f"{group}: {sum(mine)} of {len(mine)} found")


def score_answer(q):
    """Ask the model, then list everything that isn't as it should be."""
    calls = []
    earlier = [{"role": "operator", "text": q["after"]}] if q["after"] else []
    got = official.answer(q["ask"], earlier, calls.append)
    refused = got["text"] in official.NOT_FOUND.values()
    wrong = [calls[0]["error"]] if calls[0]["error"] else []
    if not q["want"] and not refused:
        wrong.append("answered a question that the pages don't cover")
    if q["want"] and refused:
        wrong.append("said that it doesn't know")
    if q["want"] and not refused:
        if not re.search(q["says"], got["text"], re.IGNORECASE):
            wrong.append(f"the answer lacks {q['says']}")
        pages = {n["page"]["url"] for n in official.NOTES if n["about"] in [*q["want"], q.get("also")]}
        if not pages & {s["url"] for s in got["sources"]}:
            wrong.append("links to another page than the one with the answer")
    return {"group": q["group"], "ask": q["ask"], "passed": not wrong, "wrong": wrong, "answer": got["text"],
            "sources": [s["url"] for s in got["sources"]], **{k: calls[0][k] for k in ("ms", "input_tokens", "output_tokens", "cost_usd", "error")}}


def main(version, group=None):
    out = ROOT / "evals" / "results" / f"questions-{version}.json"
    out.parent.mkdir(exist_ok=True)
    done = {r["ask"]: r for r in json.loads(out.read_text(encoding="utf-8"))["questions"]} if out.exists() else {}
    patient = extract.client().with_options(max_retries=5)  # waits as long as a per-minute limit asks
    extract.client = lambda: patient
    for q in load():
        if q["ask"] in done or group not in (None, q["group"]):
            continue
        r = score_answer(q)
        if r["error"] == "RateLimitError":
            print("Stopped at the model's rate limit. Run the same command again when it resets.")
            break
        done[q["ask"]] = r
        print(f"{'ok  ' if r['passed'] else 'FAIL'} {q['ask']}: {'; '.join(r['wrong']) or r['answer']}")
        rows = list(done.values())
        summary = {"version": version, "questions": len(rows), "passed": sum(r["passed"] for r in rows), "of": len(load())}
        out.write_text(json.dumps({"summary": summary, "questions": rows}, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"{sum(r['passed'] for r in done.values())} of {len(done)} passed")


if __name__ == "__main__":
    load_dotenv()
    main(*sys.argv[1:]) if len(sys.argv) > 1 else score_search()
