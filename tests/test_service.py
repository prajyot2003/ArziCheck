"""The API from start to approval, with the model replaced by tests/specimen_reader.py."""
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from openai import OpenAIError
from pydantic import ValidationError

from agent import service
from agent.extract import DocFields, drop_unprinted, mask_aadhaar
from agent.store import Store
from tests.specimen_reader import read_specimen

BUNDLES = Path(__file__).resolve().parent.parent / "data" / "bundles"
PHOTOS = BUNDLES.parent / "photos"


@pytest.fixture
def api(monkeypatch):
    for name in ("SERVICE_TOKEN", "LLM_BASE_URL", "LLM_API_KEY", "LLM_MODEL"):
        monkeypatch.setenv(name, "test")
    monkeypatch.setattr(service, "store", Store(":memory:"))
    monkeypatch.setattr(service, "extract_fields", read_specimen)
    with TestClient(service.app, headers={"Authorization": "Bearer test"}) as client:
        yield client


def start(api, bundle, files=None):
    a = json.loads((BUNDLES / bundle / "form.json").read_text(encoding="utf-8"))["applicant"]
    applicant = {"name": a["name"], "dob": a["dob"], "pin": a["pin"], "permanentPin": a.get("permanent_pin")}
    r = api.post("/v1/sessions", json={"serviceHint": "DL-INCOME", "applicant": applicant})
    assert r.status_code == 201
    upload(api, r.json()["sessionId"], *(files or sorted((BUNDLES / bundle).glob("*.txt"))))
    return r.json()["sessionId"]


def upload(api, sid, *paths):
    return send(api, sid, *[(p.name, p.read_bytes()) for p in paths])


def send(api, sid, *files):
    return api.post(f"/v1/sessions/{sid}/documents", files=[("files", f) for f in files])


def check(api, sid):
    # The test client returns only after the background check has finished.
    assert api.post("/v1/turn", json={"sessionId": sid, "input": {"type": "check"}}).status_code == 202
    return api.get(f"/v1/sessions/{sid}").json()


def decide(api, sid, approval_id, decision="approve", note=""):
    answer = {"type": "approval", "approvalId": approval_id, "decision": decision, "note": note}
    return api.post("/v1/turn", json={"sessionId": sid, "input": answer})


def test_clean_application_is_approved_and_registered(api):
    sid = start(api, "b001")
    s = check(api, sid)
    assert (s["state"], s["result"]["verdict"]) == ("AWAITING_APPROVAL", "READY")
    assert {i["status"] for i in s["result"]["items"]} == {"ok"}
    assert "text" not in s["documents"][0] and "fields" not in s["documents"][0]
    assert api.get("/v1/register").json() == []

    approval = s["approvals"][0]["approvalId"]
    assert decide(api, sid, approval).json()["state"] == "RESULT_READY"
    assert decide(api, sid, approval).status_code == 200  # a double click changes nothing
    assert decide(api, sid, approval, "reject").status_code == 409
    assert [r["applicant"] for r in api.get("/v1/register").json()] == ["Pooja Kumari"]
    assert upload(api, sid, BUNDLES / "b001" / "aadhaar.txt").status_code == 409  # approved documents are final


def test_problem_must_be_fixed_before_approval(api):
    sid = start(api, "b004")  # unsigned, and declares less than the slip shows
    s = check(api, sid)
    assert (s["state"], s["result"]["verdict"], s["approvals"]) == ("RESULT_READY", "FIX_NEEDED", [])
    issues = [i for i in s["result"]["items"] if i["status"] == "issue"]
    assert len(issues) == 2 and all(i["fix"] for i in issues)

    text = (BUNDLES / "b004" / "self_declaration.txt").read_text(encoding="utf-8")
    fixed = text.replace("2,40,000", "2,64,000").replace("______________________", "(signed) Deepak Chauhan")
    s = send(api, sid, ("self_declaration.txt", fixed)).json()
    assert (s["state"], s["result"], len(s["documents"])) == ("AWAITING_DOCS", None, 4)  # replaced, not added
    assert check(api, sid)["result"]["verdict"] == "READY"


def test_unsure_needs_a_note(api):
    sid = start(api, "b017")
    s = check(api, sid)
    assert (s["state"], s["result"]["verdict"]) == ("AWAITING_APPROVAL", "NEEDS_HUMAN")
    approval = s["approvals"][0]["approvalId"]
    assert decide(api, sid, approval).status_code == 422
    assert decide(api, sid, approval, note="Read Rs 21,000 on the paper slip").status_code == 200


def test_rejecting_keeps_it_out_of_the_register(api):
    sid = start(api, "b001")
    approval = check(api, sid)["approvals"][0]["approvalId"]
    assert decide(api, sid, approval, "reject").status_code == 200
    assert api.get("/v1/register").json() == []


def test_model_down_can_be_retried_without_reading_twice(api, monkeypatch):
    sid = start(api, "b001")
    calls = []

    def fails_on_third(text):
        calls.append(text)
        if len(calls) == 3:
            raise OpenAIError("quota")
        return read_specimen(text)

    monkeypatch.setattr(service, "extract_fields", fails_on_third)
    s = check(api, sid)
    assert (s["state"], s["error"]["code"], s["error"]["retryable"], s["result"]) == ("FAILED", "MODEL_UNAVAILABLE", True, None)
    assert check(api, sid)["result"]["verdict"] == "READY"
    assert len(calls) == 5  # 2 read, 1 failed, then only the 2 left


def test_unreadable_document_never_gives_ready(api, monkeypatch):
    def garbled_bill(text):
        if "ELECTRICITY" in text:
            DocFields.model_validate({})
        return read_specimen(text)

    monkeypatch.setattr(service, "extract_fields", garbled_bill)
    s = check(api, start(api, "b001"))
    assert (s["result"]["verdict"], s["approvals"]) == ("NEEDS_HUMAN", [])  # expenditure proof is missing too
    with pytest.raises(ValidationError):
        garbled_bill("ELECTRICITY")


def test_restart_during_a_check_can_be_retried(api):
    sid = start(api, "b001")
    with service.store.edit(sid) as s:
        s["state"] = "CHECKING"
    assert upload(api, sid, BUNDLES / "b001" / "aadhaar.txt").status_code == 409
    with TestClient(service.app, headers={"Authorization": "Bearer test"}) as restarted:
        assert restarted.get(f"/v1/sessions/{sid}").json()["state"] == "FAILED"


def test_bad_requests_are_refused(api):
    sid = start(api, "b001")
    assert api.get("/v1/register", headers={"Authorization": "Bearer wrong"}).status_code == 401
    assert api.get("/v1/sessions/ses_nope").json()["error"]["code"] == "SESSION_NOT_FOUND"
    assert send(api, sid, ("aadhaar.pdf", b"%PDF")).json()["error"]["code"] == "UNSUPPORTED_FILE"
    assert send(api, sid, ("a.txt", b"\xff\xd8")).json()["error"]["code"] == "UNSUPPORTED_FILE"
    assert send(api, sid, ("a.txt", b"x" * 50_001)).json()["error"]["code"] == "FILE_TOO_LARGE"
    applicant = {"name": "Pooja Kumari", "dob": "2001-04-12", "pin": "11008"}
    r = api.post("/v1/sessions", json={"serviceHint": "DL-INCOME", "applicant": applicant})
    assert (r.status_code, r.json()["error"]["code"]) == (422, "VALIDATION_ERROR")


def test_aadhaar_number_is_never_stored(api):
    assert mask_aadhaar("1234 5678 9012, 123456789012, 1234 5678 9012 3456") == "XXXX XXXX 9012, XXXX XXXX 9012, XXXX XXXX 3456"
    assert mask_aadhaar("Delhi - 110085, 05/11/2026, Rs 2,64,000") == "Delhi - 110085, 05/11/2026, Rs 2,64,000"
    sid = start(api, "b001")
    s = send(api, sid, ("aadhaar.txt", "आधार 1234 5678 9012")).json()
    assert s["documents"][-1]["numberHidden"] is True
    assert "1234 5678" not in json.dumps(service.store.get(sid))


def test_photos_are_read_and_a_blurred_one_is_never_guessed(api):
    clear = sorted((PHOTOS / "b019").glob("*.jpg"))
    assert check(api, start(api, "b019", clear))["result"]["verdict"] == "READY"

    sid = start(api, "b019", clear[1:] + [PHOTOS / "blurred" / "aadhaar.jpg"])
    blurred = next(d for d in api.get(f"/v1/sessions/{sid}").json()["documents"] if d["file"] == "aadhaar.jpg")
    assert blurred["status"] == "unreadable" and "in focus" in blurred["problem"]
    s = check(api, sid)
    assert s["result"]["verdict"] == "NEEDS_HUMAN" and s["approvals"] == []  # the identity proof is missing too


def test_aadhaar_photo_is_held_back_when_its_number_was_not_found(api, monkeypatch):
    monkeypatch.setattr(service, "read_photo", lambda data: "Unique Identification Authority of India\nPooja Kumari\n12B4")
    sid = start(api, "b001")
    d = send(api, sid, ("front.jpg", b"")).json()["documents"][-1]
    assert d["status"] == "unreadable" and "masked Aadhaar" in d["problem"]
    assert "12B4" not in json.dumps(service.store.get(sid))


def test_misread_aadhaar_numbers_are_hidden_too():
    for number in ("1234 5#78 9012", "1234 567 9012", "1234-5678-9012", "1234   5678   9012", "- 110085\n1234 5678 9012"):
        masked = mask_aadhaar(number)
        assert "1234" not in masked and masked.endswith("9012"), masked
    assert mask_aadhaar("- 110085\n1234 5678 9012").startswith("- 110085")


def test_values_the_model_made_up_are_dropped():
    fields = read_specimen((BUNDLES / "b001" / "salary_slip.txt").read_text(encoding="utf-8"))
    smudged = "Pay Slip\nEmployee Name : Pooja Kumari\nGross Earnings   [unreadable]"
    assert drop_unprinted(fields.model_copy(), smudged).monthly_income is None
    assert drop_unprinted(fields.model_copy(), "Pooja Kumari Gross Rs. 22,000").monthly_income == 22000
    assert drop_unprinted(fields.model_copy(), "Puja Kumari Gross Rs. 22,000").name is None
