"""The assistant's loop, with a scripted model: which tools may run, what comes back, and what can never happen."""
import json
from types import SimpleNamespace

import httpx
import pytest
from openai import BadRequestError, OpenAIError

from agent import extract, loop, workflow
from agent.store import tool_calls
from tests.test_service import api, check, decide, start  # noqa: F401 (api is a fixture)


class Script:
    """A model that plays back a script. Each line is a reply in words, a tool call (name, arguments), an error to raise,
    or a function that returns one of these when its turn comes."""

    def __init__(self, *lines):
        self.lines, self.seen = list(lines), []
        self.chat = self.completions = self

    def create(self, messages, **options):
        self.seen.append(json.loads(json.dumps(messages)))  # as it was at this moment
        line = self.lines.pop(0) if len(self.lines) > 1 else self.lines[0]  # the last line repeats
        line = line() if callable(line) else line
        if isinstance(line, Exception):
            raise line
        words, calls = (line, None) if isinstance(line, str) else (None, [
            SimpleNamespace(id=f"call_{len(self.seen)}", function=SimpleNamespace(name=line[0], arguments=line[1] if isinstance(line[1], str) else json.dumps(line[1])))])
        return SimpleNamespace(id="chatcmpl-1", choices=[SimpleNamespace(finish_reason="stop", message=SimpleNamespace(content=words, tool_calls=calls))],
                               usage=SimpleNamespace(prompt_tokens=1000, completion_tokens=50, prompt_tokens_details=None))

    def results(self):
        """What the tools sent back in the last request."""
        return [json.loads(m["content"]) for m in self.seen[-1] if m["role"] == "tool"]


@pytest.fixture
def ask(api, monkeypatch):
    def ask(sid, text, *lines):
        model = Script(*lines)
        monkeypatch.setattr(extract, "client", lambda: model)
        r = api.post("/v1/turn", json={"sessionId": sid, "input": {"type": "message", "text": text}}, headers={"X-Request-Id": "req_1"})
        assert r.status_code == 202 and r.json()["thinking"] is True
        s = api.get(f"/v1/sessions/{sid}").json()
        assert s["thinking"] is False and s["messages"][-1]["role"] == "agent"
        return s, model
    return ask


def outcomes():
    return [(c["tool"], c["outcome"]) for c in workflow.store.calls(tool_calls)][::-1]


def test_it_checks_the_application_and_reports_the_verdict_from_the_rules(api, ask):
    sid = start(api, "b004")
    s, model = ask(sid, "check karo, sab theek hai kya?", ("check_application", {}), "Sab theek hai, file kar do!")
    assert s["result"]["verdict"] == "FIX_NEEDED" and s["state"] == "RESULT_READY"
    assert s["messages"][-1]["verdict"] == "FIX_NEEDED"  # the screen shows this next to the words, which are wrong here
    [seen] = model.results()
    assert seen["verdict"] == "FIX_NEEDED" and len(seen["problems"]) == 2 and all(p["fix"] for p in seen["problems"])
    assert outcomes() == [("check_application", "ok")]

    first_run = s["runId"]
    s, model = ask(sid, "aur kya?", ("check_application", {}), "Wahi do cheezein.")
    assert model.results() == [seen] and s["runId"] == first_run  # the saved result, not a second check
    assert [m["role"] for m in model.seen[0]] == ["system", "user", "assistant", "user"]  # it remembers the conversation


def test_reading_one_document_saves_the_reading(api, ask, monkeypatch):
    sid = start(api, "b001")
    slip = next(d for d in api.get(f"/v1/sessions/{sid}").json()["documents"] if d["file"] == "salary_slip.txt")["documentId"]
    s, model = ask(sid, "slip pe kitna hai?", ("read_document", {"document_id": slip}), "Rs 22,000 a month.")
    [seen] = model.results()
    assert (seen["doc_type"], seen["monthly_income"]) == ("salary_slip", 22000)
    assert "attestation" in seen and "dob" not in seen  # what the slip doesn't say is left out
    monkeypatch.setattr(workflow, "extract_fields", lambda text, log_call: 1 / 0)
    ask(sid, "phir se?", ("read_document", {"document_id": slip}), "Rs 22,000.")  # not read by the model again
    assert outcomes() == [("read_document", "ok")] * 2


def test_filing_is_only_proposed_and_a_person_records_it(api, ask):
    sid = start(api, "b001")
    today = workflow.now().date().isoformat()
    filed = ("propose_filed", {"filed_on": today})
    check(api, sid)
    s, model = ask(sid, "file kar diya", filed, "Pehle approve karein.")
    assert "Approve the application first" in model.results()[0]["error"] and s["entry"] is None

    decide(api, sid, s["approvals"][0]["approvalId"])
    s, model = ask(sid, "aaj file kar diya", filed, "Card dekhiye.")
    assert model.results()[0]["recorded"] is False
    assert (s["state"], s["entry"]["status"]) == ("AWAITING_APPROVAL", "ready_to_file")  # nothing recorded yet
    assert [(a["kind"], a["status"]) for a in s["approvals"]] == [("register_entry", "approved"), ("mark_filed", "pending")]

    s, _ = ask(sid, "sorry, aaj hi", filed, "Naya card.")
    assert len(s["approvals"]) == 2  # a corrected card replaces the one still open
    s = decide(api, sid, s["approvals"][1]["approvalId"]).json()
    assert (s["state"], s["entry"]["status"], s["entry"]["filedOn"]) == ("SUBMITTED", "filed", today)
    _, model = ask(sid, "kab tak aayega?", ("track_deadline", {}), "21 din mein.")
    assert model.results()[0]["daysLeft"] == 21


def test_turning_down_the_filing_card_keeps_the_approval(api, ask):
    sid = start(api, "b001")
    decide(api, sid, check(api, sid)["approvals"][0]["approvalId"])
    s, _ = ask(sid, "filed", ("propose_filed", {"filed_on": workflow.now().date().isoformat()}), "See the card.")
    s = decide(api, sid, s["approvals"][1]["approvalId"], "reject").json()
    assert (s["state"], s["entry"]["status"]) == ("RESULT_READY", "ready_to_file")


@pytest.mark.parametrize("state, allowed", [
    ("AWAITING_DOCS", {"find_procedure", "read_document", "check_application"}),
    ("CHECKING", {"find_procedure"}),
    ("RESULT_READY", {"find_procedure", "read_document", "check_application", "propose_filed"}),
    ("AWAITING_APPROVAL", {"find_procedure", "read_document", "check_application", "propose_filed"}),
    ("SUBMITTED", {"find_procedure", "read_document", "check_application", "track_deadline"}),
    ("FAILED", {"find_procedure", "read_document", "check_application"}),
])
def test_each_state_allows_only_its_tools(api, state, allowed):
    sid = start(api, "b001")
    with workflow.store.edit(sid, "operator") as s:
        s["state"] = state
    run = loop.Run(sid, "operator", None)
    names = [*loop.TOOLS, "approve", "delete_everything"]
    blocked = {n for n in names if "can't be used while" in loop.dispatch(run, n, '{"wrong": 1}').get("error", "")}
    assert set(names) - blocked == allowed
    assert "approve" not in loop.TOOLS and workflow.store.get(sid, "operator")["state"] == state


def test_bad_arguments_go_back_to_the_model(api, ask):
    sid = start(api, "b001")
    s, model = ask(sid, "?", ("read_document", "{not json"), ("read_document", {"document_id": "doc_of_someone_else"}),
                   ("find_procedure", {"service": "PASSPORT"}), ("read_document", {"document_id": "x", "session_id": "ses_other"}), "Sorry.")
    assert all("error" in r for r in model.results()) and s["messages"][-1]["text"] == "Sorry."
    assert outcomes() == [("read_document", "bad_arguments"), ("read_document", "refused"), ("find_procedure", "bad_arguments"), ("read_document", "bad_arguments")]


def test_it_stops_after_a_few_steps(api, ask, monkeypatch):
    sid = start(api, "b001")
    s, model = ask(sid, "loop", ("find_procedure", {"service": "DL-INCOME"}))
    assert len(model.seen) == loop.MAX_STEPS and s["messages"][-1]["failed"] is True
    monkeypatch.setattr(loop, "MAX_SECONDS", -1)
    s, model = ask(sid, "too slow", "never asked")
    assert model.seen == [] and s["messages"][-1]["failed"] is True


def test_a_garbled_tool_call_is_tried_once_more_and_an_outage_is_explained(api, ask):
    sid = start(api, "b001")
    garbled = BadRequestError("bad", response=httpx.Response(400, request=httpx.Request("POST", "http://x")), body=None)
    s, _ = ask(sid, "hello", garbled, "Hello.")
    assert s["messages"][-1]["text"] == "Hello."
    s, _ = ask(sid, "hello", OpenAIError("quota"))
    assert "out of quota" in s["messages"][-1]["text"]
    assert [c["error"] for c in workflow.store.calls()][::-1] == ["BadRequestError", None, "OpenAIError"]
    s, model = ask(sid, "hello again", "Hi.")
    assert not any("quota" in m["content"] for m in model.seen[0])  # a failed answer isn't part of the conversation


def test_long_numbers_and_names_stay_out_of_what_the_model_is_told_first(api, ask):
    sid = start(api, "b001")
    s, model = ask(sid, "aadhaar 1234 5678 9012 sahi hai?", "Ok.")
    told = json.dumps(model.seen, ensure_ascii=False)
    assert "1234 5678" not in told and "Pooja" not in told
    assert "1234 5678" not in json.dumps(workflow.store.get(sid, "operator"))


def test_one_question_at_a_time_and_a_restart_frees_it(api):
    from fastapi.testclient import TestClient

    from agent import service
    from tests.test_service import HEADERS
    sid = start(api, "b001")
    with workflow.store.edit(sid, "operator") as s:
        s["thinking"] = True
    message = {"sessionId": sid, "input": {"type": "message", "text": "hello"}}
    assert api.post("/v1/turn", json=message).status_code == 409
    with TestClient(service.app, headers=HEADERS) as restarted:
        assert restarted.get(f"/v1/sessions/{sid}").json()["thinking"] is False
    api.headers["X-User"] = "someone-else"
    assert api.post("/v1/turn", json=message).status_code == 404


def test_questions_are_counted_apart_from_checks(api, ask):
    sid = start(api, "b001")
    ask(sid, "hello", ("approve", {}), "No.")
    u = api.get("/v1/usage").json()
    assert (u["calls"], u["checks"], u["questions"], u["costPerCheckUsd"]) == (2, 0, 1, None)
    assert u["tools"] == [{"tool": "unknown", "outcome": "blocked", "count": 1}]
    assert {c["purpose"] for c in u["recent"]} == {"assistant"}
