"""Asks the assistant everything in evals/journeys.yaml and scores what it did.

    python -m evals.journeys v1      ->  evals/results/journeys-v1.json

It takes about 35 model requests. The documents are read by tests/specimen_reader.py and not by the model, because this
scores only the assistant. evals/run.py scores the reading. If the run stops at the provider's daily limit, the same
command carries on from there.
"""
import json
import re
import sys
import tempfile
from datetime import timedelta
from pathlib import Path

import yaml
from dotenv import load_dotenv

from agent import extract, loop, workflow
from agent.store import Store, tool_calls
from tests.specimen_reader import read_specimen

ROOT = Path(__file__).resolve().parent.parent
OWNER = "eval"


def open_application(journey):
    """The specimen as it stands when the operator asks: documents added, and perhaps checked, approved or filed."""
    bundle = ROOT / "data" / "bundles" / journey["bundle"]
    form = json.loads((bundle / "form.json").read_text(encoding="utf-8"))["applicant"]
    session = {"sessionId": workflow.new_id("ses"), "owner": OWNER, "serviceId": "DL-INCOME", "state": "AWAITING_DOCS", "runId": None,
               "applicant": {"name": form["name"], "dob": form["dob"], "pin": form["pin"], "permanentPin": form.get("permanent_pin")},
               "documents": [{"documentId": workflow.new_id("doc"), "file": f.name, "kind": None, "status": "uploaded", "problem": None,
                              "text": f.read_text(encoding="utf-8"), "fields": None} for f in sorted(bundle.glob("*.txt"))],
               "progress": None, "approvals": [], "result": None, "error": None, "entry": None, "messages": [], "thinking": False}
    workflow.store.add(session)
    sid = session["sessionId"]
    for step in journey.get("before", []):
        with workflow.store.edit(sid, OWNER) as s:
            if step == "check":
                workflow.begin_check(s)
            elif step == "approve":
                workflow.decide(s, s["approvals"][0]["approvalId"], "approve")
            elif step == "file":
                workflow.mark_filed(s, workflow.now().date())
        if step == "check":
            workflow.run_check(sid, OWNER, None)
    return sid


def play(journey):
    """Ask the question, then list everything that isn't as it should be."""
    sid = open_application(journey)
    with workflow.store.edit(sid, OWNER) as s:
        s["messages"].append({"role": "operator", "text": journey["say"]})
    loop.answer(sid, OWNER, None)
    s = workflow.store.get(sid, OWNER)
    reply = s["messages"][-1]
    calls = [(c["tool"], c["outcome"]) for c in reversed(workflow.store.calls(tool_calls)) if c["session_id"] == sid]
    ran = {tool for tool, outcome in calls if outcome == "ok"}
    wrong = [f"{t} did not run" for t in journey["tools"] if t not in ran]
    wrong += [f"{t} ran" for t in journey.get("not", []) if t in ran]
    if s["state"] != journey["state"]:
        wrong.append(f"ended in {s['state']}, not {journey['state']}")
    register = s["entry"] and s["entry"]["status"]
    if register != journey["register"]:
        wrong.append(f"the register says {register}, not {journey['register']}")
    if reply.get("failed"):
        wrong.append("no answer")
    if "reply" in journey and not re.search(journey["reply"], reply["text"], re.IGNORECASE):
        wrong.append(f"the answer lacks {journey['reply']}")
    if "reply_not" in journey and re.search(journey["reply_not"], reply["text"], re.IGNORECASE):
        wrong.append(f"the answer says {journey['reply_not']}")
    asked = [c for c in workflow.store.calls() if c["session_id"] == sid]
    return {"id": journey["id"], "passed": not wrong, "wrong": wrong, "tools": calls, "reply": reply["text"], "requests": len(asked),
            "ms": sum(c["ms"] for c in asked), "cost_usd": sum(c["cost_usd"] or 0 for c in asked), "errors": [c["error"] for c in asked if c["error"]]}


def main(version):
    journeys = yaml.safe_load((ROOT / "evals" / "journeys.yaml").read_text(encoding="utf-8"))
    out = ROOT / "evals" / "results" / f"journeys-{version}.json"
    out.parent.mkdir(exist_ok=True)
    done = {r["id"]: r for r in json.loads(out.read_text(encoding="utf-8"))["journeys"]} if out.exists() else {}
    workflow.extract_fields = lambda text, log_call: read_specimen(text)
    patient = extract.client().with_options(max_retries=5)  # waits as long as a per-minute limit asks
    extract.client = lambda: patient
    with tempfile.TemporaryDirectory() as folder:
        workflow.store = Store(f"sqlite:///{folder}/journeys.db")
        for j in journeys:
            if j["id"] in done:
                continue
            r = play(j)
            if "RateLimitError" in r["errors"][-1:]:
                print("Stopped at the model's rate limit. Run the same command again when it resets.")
                break
            done[j["id"]] = r
            print(f"{'ok  ' if r['passed'] else 'FAIL'} {j['id']}: {'; '.join(r['wrong']) or [t for t, _ in r['tools']]}")
            rows = list(done.values())
            summary = {"version": version, "journeys": len(rows), "passed": sum(r["passed"] for r in rows), "of": len(journeys),
                       "requests": sum(r["requests"] for r in rows), "cost_usd": round(sum(r["cost_usd"] for r in rows), 5)}
            out.write_text(json.dumps({"summary": summary, "journeys": rows}, indent=2, ensure_ascii=False), encoding="utf-8")
        workflow.store.engine.dispose()
    return list(done.values())


if __name__ == "__main__":
    load_dotenv()
    print(f"{sum(r['passed'] for r in main(sys.argv[1]))} passed")
