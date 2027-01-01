"""The API from start to approval, with the model replaced by tests/specimen_reader.py."""
import io
import json
import logging
import os
import re
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from functools import cache
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from openai import OpenAIError
from PIL import Image, ImageDraw, ImageFont
from pydantic import ValidationError

from agent import extract, photo, service, workflow
from agent.extract import KIND_WORDS, DocFields, drop_unprinted, mask_aadhaar, printed_kind
from agent.logs import Redacted
from agent.photo import UnreadablePhoto, hide_number_rows, read_photo, readable
from agent.store import Store, meta
from tests.specimen_reader import read_specimen

BUNDLES = Path(__file__).resolve().parent.parent / "data" / "bundles"
PHOTOS = BUNDLES.parent / "photos"


read_photo_once = cache(read_photo)  # several tests use the same photos
HEADERS = {"Authorization": "Bearer test", "X-User": "operator"}


@pytest.fixture
def api(monkeypatch, tmp_path):
    for name in ("SERVICE_TOKEN", "LLM_BASE_URL", "LLM_API_KEY", "LLM_MODEL"):
        monkeypatch.setenv(name, "test")
    store = Store(os.environ.get("TEST_DATABASE_URL") or f"sqlite:///{tmp_path}/test.db")  # CI runs these on Postgres
    meta.drop_all(store.engine)
    meta.create_all(store.engine)
    monkeypatch.setattr(workflow, "store", store)
    monkeypatch.setattr(workflow, "extract_fields", lambda text, log_call: read_specimen(text))
    monkeypatch.setattr(service, "read_photo", read_photo_once)
    with TestClient(service.app, headers=HEADERS) as client:
        yield client
    store.engine.dispose()


def start(api, bundle, files=None):
    a = json.loads((BUNDLES / bundle / "form.json").read_text(encoding="utf-8"))["applicant"]
    applicant = {"name": a["name"], "dob": a["dob"], "pin": a["pin"], "permanentPin": a.get("permanent_pin")}
    r = api.post("/v1/sessions", json={"serviceHint": "DL-INCOME", "applicant": applicant, "consent": True})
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
    assert s["entry"] is None

    approval = s["approvals"][0]["approvalId"]
    assert decide(api, sid, approval).json()["state"] == "RESULT_READY"
    assert decide(api, sid, approval).status_code == 200  # a double click changes nothing
    assert decide(api, sid, approval, "reject").status_code == 409
    [row] = api.get("/v1/sessions").json()
    assert (row["entry"]["applicant"], row["entry"]["status"]) == ("Pooja Kumari", "ready_to_file")
    assert (row["sessionId"], row["verdict"], row["approval"], row["documents"]) == (sid, "READY", "approved", 4)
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
    assert api.get(f"/v1/sessions/{sid}").json()["entry"] is None


def test_model_down_can_be_retried_without_reading_twice(api, monkeypatch):
    sid = start(api, "b001")
    calls = []

    def fails_on_third(text, log_call):
        calls.append(text)
        if len(calls) == 3:
            raise OpenAIError("quota")
        return read_specimen(text)

    monkeypatch.setattr(workflow, "extract_fields", fails_on_third)
    s = check(api, sid)
    assert (s["state"], s["error"]["code"], s["error"]["retryable"], s["result"]) == ("FAILED", "MODEL_UNAVAILABLE", True, None)
    assert check(api, sid)["result"]["verdict"] == "READY"
    assert len(calls) == 5  # 2 read, 1 failed, then only the 2 left


def test_unreadable_document_never_gives_ready(api, monkeypatch):
    def garbled_bill(text, log_call=None):
        if "ELECTRICITY" in text:
            DocFields.model_validate({})
        return read_specimen(text)

    monkeypatch.setattr(workflow, "extract_fields", garbled_bill)
    s = check(api, start(api, "b001"))
    assert (s["result"]["verdict"], s["approvals"]) == ("NEEDS_HUMAN", [])  # expenditure proof is missing too
    with pytest.raises(ValidationError):
        garbled_bill("ELECTRICITY")


def test_restart_during_a_check_can_be_retried(api):
    sid = start(api, "b001")
    with workflow.store.edit(sid, "operator") as s:
        s["state"] = "CHECKING"
    assert upload(api, sid, BUNDLES / "b001" / "aadhaar.txt").status_code == 409
    with TestClient(service.app, headers=HEADERS) as restarted:
        assert restarted.get(f"/v1/sessions/{sid}").json()["state"] == "FAILED"


def test_bad_requests_are_refused(api):
    sid = start(api, "b001")
    assert api.get("/v1/sessions", headers={"Authorization": "Bearer wrong"}).status_code == 401
    assert api.get("/v1/sessions/ses_nope").json()["error"]["code"] == "SESSION_NOT_FOUND"
    assert send(api, sid, ("aadhaar.pdf", b"%PDF")).json()["error"]["code"] == "UNSUPPORTED_FILE"
    assert send(api, sid, ("a.txt", b"\xff\xd8")).json()["error"]["code"] == "UNSUPPORTED_FILE"
    assert send(api, sid, ("a.txt", b"x" * 50_001)).json()["error"]["code"] == "FILE_TOO_LARGE"
    applicant = {"name": "Pooja Kumari", "dob": "2001-04-12", "pin": "11008"}
    r = api.post("/v1/sessions", json={"serviceHint": "DL-INCOME", "applicant": applicant, "consent": True})
    assert (r.status_code, r.json()["error"]["code"]) == (422, "VALIDATION_ERROR")


def test_no_papers_without_consent(api):
    body = {"serviceHint": "DL-INCOME", "applicant": {"name": "Pooja Kumari", "dob": "2001-04-12", "pin": "110085"}}
    for consent in ({}, {"consent": False}):
        assert api.post("/v1/sessions", json={**body, **consent}).status_code == 422
    assert api.get("/v1/sessions").json() == []
    assert api.post("/v1/sessions", json={**body, "consent": True}).json()["consentAt"]

    specimen = api.post("/v1/samples/in-order").json()
    assert specimen["consentAt"] is None
    r = upload(api, specimen["sessionId"], BUNDLES / "b001" / "aadhaar.txt")
    assert (r.status_code, r.json()["error"]["code"]) == (403, "CONSENT_NEEDED")


def test_an_application_can_be_deleted_at_once(api):
    sid, other = start(api, "b001"), start(api, "b004")
    check(api, sid)
    with workflow.store.edit(sid, "operator") as s:
        s["thinking"] = True
    assert api.delete(f"/v1/sessions/{sid}").status_code == 409  # the answer still has to be saved somewhere
    with workflow.store.edit(sid, "operator") as s:
        s["thinking"] = False
    assert api.delete(f"/v1/sessions/{sid}", headers={"X-User": "someone-else"}).status_code == 404
    assert api.delete(f"/v1/sessions/{sid}").json() == {"deleted": True}
    assert api.get(f"/v1/sessions/{sid}").status_code == api.delete(f"/v1/sessions/{sid}").status_code == 404
    assert [r["sessionId"] for r in api.get("/v1/sessions").json()] == [other]


def test_old_applications_are_deleted_on_the_day_the_page_shows(api, monkeypatch):
    today = workflow.now()
    waiting, filed = start(api, "b001"), start(api, "b001")
    assert decide(api, filed, check(api, filed)["approvals"][0]["approvalId"]).status_code == 200
    turn = {"sessionId": filed, "input": {"type": "filed", "filedOn": today.date().isoformat()}}
    s = api.post("/v1/turn", json=turn).json()
    shown = {sid: date.fromisoformat(api.get(f"/v1/sessions/{sid}").json()["deleteOn"]) for sid in (waiting, filed)}
    assert shown[waiting] == today.date() + timedelta(days=7)
    assert shown[filed] == date.fromisoformat(s["entry"]["dueOn"]) + timedelta(days=7) > shown[waiting]

    def left_on(day):
        monkeypatch.setattr(workflow, "now", lambda: today.replace(year=day.year, month=day.month, day=day.day))
        workflow.delete_old()
        return {r["sessionId"] for r in api.get("/v1/sessions").json()}

    assert left_on(shown[waiting] - timedelta(days=1)) == {waiting, filed}
    with workflow.store.edit(waiting, "operator") as s:
        s["state"] = "CHECKING"
    assert left_on(shown[waiting]) == {waiting, filed}  # never under a check that is still running
    with workflow.store.edit(waiting, "operator") as s:
        s["state"] = "AWAITING_DOCS"
    assert left_on(shown[waiting]) == {filed}
    assert left_on(shown[filed]) == set()


def test_adding_a_paper_starts_the_week_again(api):
    sid = start(api, "b001")
    with workflow.store.edit(sid, "operator") as s:
        s["updatedAt"] = "2026-01-01T10:00:00+05:30"
    assert api.get(f"/v1/sessions/{sid}").json()["deleteOn"] == "2026-01-08"
    s = upload(api, sid, BUNDLES / "b001" / "aadhaar.txt").json()
    assert date.fromisoformat(s["deleteOn"]) == workflow.now().date() + timedelta(days=7)


def test_the_running_app_deletes_old_applications_by_itself(api):
    sid = start(api, "b001")
    with workflow.store.edit(sid, "operator") as s:
        s["updatedAt"] = "2026-01-01T10:00:00+05:30"
    with TestClient(service.app, headers=HEADERS) as restarted:
        for _ in range(100):
            if restarted.get(f"/v1/sessions/{sid}").status_code == 404:
                return
            time.sleep(0.02)
    raise AssertionError("still there")


def test_aadhaar_number_is_never_stored(api):
    assert mask_aadhaar("1234 5678 9012, 123456789012, 1234 5678 9012 3456") == "XXXX XXXX 9012, XXXX XXXX 9012, XXXX XXXX 3456"
    assert mask_aadhaar("Delhi - 110085, 05/11/2026, Rs 2,64,000") == "Delhi - 110085, 05/11/2026, Rs 2,64,000"
    sid = start(api, "b001")
    s = send(api, sid, ("aadhaar.txt", "आधार 1234 5678 9012")).json()
    assert s["documents"][-1]["numberHidden"] is True
    assert "1234 5678" not in json.dumps(workflow.store.get(sid, "operator"))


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
    assert "12B4" not in json.dumps(workflow.store.get(sid, "operator"))


def test_misread_aadhaar_numbers_are_hidden_too():
    for number in ("1234 5#78 9012", "1234 567 9012", "1234-5678-9012", "1234   5678   9012", "- 110085\n1234 5678 9012"):
        masked = mask_aadhaar(number)
        assert "1234" not in masked and masked.endswith("9012"), masked
    assert mask_aadhaar("- 110085\n1234 5678 9012").startswith("- 110085")
    assert mask_aadhaar("1234\n5678\n9012") == "XXXX XXXX 9012"  # split over rows


@pytest.mark.parametrize("above", ["DOB: 14/08/1996", "DOB: 14-08-1996", "Year of Birth : 1996"])
@pytest.mark.parametrize("number", ["1234 5678 9012", "1234 56789012", "9123 4567 8901 9012"])
def test_the_birth_year_above_an_aadhaar_number_is_not_part_of_it(above, number):
    assert mask_aadhaar(f"{above}\n{number}") == f"{above}\nXXXX XXXX 9012"


@pytest.mark.parametrize("number", ["1234 5678 9012", "1234 56789012", "1234   5678   9012", "1234 5#78 9012", "[unreadable]   5678   9012"])
def test_a_number_read_on_the_same_row_as_the_birth_date_does_not_hide_the_year(number):
    """What a real card gave on 1 January: 'DOB:14/08/XXXX XXXX 9012'."""
    for gap in ("", " ", "   "):
        row = f"fa/DOB:14/08/1996{gap}{number}\nMALE"
        assert hide_number_rows(mask_aadhaar(row)) == f"fa/DOB:14/08/1996{gap}XXXX XXXX 9012\nMALE"


def photo_of(rows, turn=0, edge=""):
    """A picture of some rows of text. "edge" is printed sideways along the left side, as the issue date is on an Aadhaar card."""
    page = Image.new("RGB", (1000, 120 + 90 * len(rows)), "white")
    strip = Image.new("RGB", (page.height, 50), "white")
    ImageDraw.Draw(strip).text((60, 8), edge, fill="black", font=ImageFont.load_default(26))
    page.paste(strip.rotate(90, expand=True), (0, 0))
    for n, row in enumerate(rows):
        ImageDraw.Draw(page).text((80, 60 + 90 * n), row, fill="black", font=ImageFont.load_default(44))
    out = io.BytesIO()
    page.rotate(turn, expand=True).save(out, "JPEG")
    return out.getvalue()


@pytest.mark.parametrize("turn", [0, 90, 180, 270])
def test_a_number_is_hidden_whichever_way_the_photo_is_turned(api, monkeypatch, turn):
    monkeypatch.setattr(service, "read_photo", read_photo)
    sid = start(api, "b001")
    card = photo_of(["Pooja Kumari", "Date of Birth: 12/04/2001", "FEMALE", "1234        5678        9012"], turn)
    assert send(api, sid, ("card.jpg", card)).json()["documents"][-1]["numberHidden"] is True
    rows = workflow.store.get(sid, "operator")["documents"][-1]["text"].splitlines()
    assert (rows[0], rows[-1]) == ("Pooja Kumari", "XXXX XXXX 9012")


FRONT = photo_of(["Government of India", "Pooja Kumari", "DOB: 12/04/2001", "FEMALE", "1234 5678 9012"], edge="Aadhaar no. issued: 12/03/2015")
BACK = photo_of(["Unique Identification Authority of India", "D/O Ramesh Prasad, H.No. 1,", "Delhi - 110085", "1234 5678 9012"], edge="Details as on: 14/02/2024")


def test_two_photos_of_one_aadhaar_card_are_one_paper(api, monkeypatch):
    """The back has no name or date of birth and the front has no PIN code, so both used to be called unreadable, however clear they were."""
    monkeypatch.setattr(service, "read_photo", read_photo)
    rest = [p for p in sorted((BUNDLES / "b001").glob("*.txt")) if p.stem != "aadhaar"]
    sid = start(api, "b001", rest)
    send(api, sid, ("front.jpg", FRONT))
    lines = workflow.store.get(sid, "operator")["documents"][-1]["text"].splitlines()
    assert lines[1] == "Pooja Kumari" and lines[2].endswith("12/04/2001") and lines[-1].endswith("12/03/2015")  # each on its own row
    items = check(api, sid)["result"]["items"]
    assert {i["requirementId"] for i in items if i.get("issueCode") == "SIDE_MISSING"} == {"present_address_proof"}

    send(api, sid, ("back.jpg", BACK))
    items = check(api, sid)["result"]["items"]
    assert [i["evidence"] for i in items if i["status"] != "ok"] == [
        "front.jpg + back.jpg: could not read in the photo that it is self-attested, look at the paper"]


def test_a_sure_date_in_an_unsure_line_is_kept():
    def line(text, scores):
        return readable(text, sum(scores) / len(scores), [(c, s, None) for c, s in zip(text.replace(" ", ""), scores, strict=True)])

    date = [0.98] * 10
    assert line("ae 09t/008 14/08/1996", [0.2] * 9 + date) == "[unreadable] 14/08/1996"  # जन्म तिथि/DOB: in a photo with glare
    assert line("羽图 DOB：14／08／1996", [0.1] * 6 + date) == "[unreadable] 14/08/1996"
    assert line("ae 09t/008 14/08/1996", [0.2] * 9 + [0.98] * 9 + [0.5]) == "[unreadable]"  # the last digit is a guess
    assert line("1234 5678 9012", [0.7] * 12) == "[unreadable]"
    assert line("DOB：14／08／1996", [0.98] * 14) == "DOB:14/08/1996"


def test_a_slash_missing_from_a_birth_date_is_put_back():
    def sure(text):
        return readable(text, 0.95, [])

    for text in ("fa/DOB:14/08/1996", "fa/DOB:1408/1996", "fa/DOB:14/081996", "fa/DOB:14081996"):
        assert mask_aadhaar(sure(text)) == "fa/DOB:14/08/1996", text
    for text in ("DOB: 14/08/1996", "Receipt No. 1408/1996", "1408 1996 2005", "DOB: 1408 1996 2005", "DOB: 1996"):
        assert sure(text) == text


def test_no_line_of_an_upright_page_is_turned_around(monkeypatch):
    """The recogniser took clear lines such as "जन्म तिथि/DOB: 14/08/1996" for upside down, and then could not read them."""
    rows = ["Pooja Kumari", "Date of Birth: 12/04/2001", "FEMALE", "XXXX XXXX 9012"]
    upright, real = read_photo(photo_of(rows)), photo.read_lines

    def turns_one_line(image, turn_lines):
        found = real(image, turn_lines)
        if turn_lines:
            box, _, _, characters = found[1]
            found[1] = (box, "1007/80/21 :Y+", 0.4, [(c, 0.4, place) for c, _, place in reversed(characters)])
        return found

    monkeypatch.setattr(photo, "read_lines", turns_one_line)
    assert read_photo(photo_of(rows)) == upright and "12/04/2001" in upright


def test_a_row_that_is_only_a_misread_number_is_hidden():
    for row in ("0922   27291   2150", "0864   4412   2 2150", "0807   X XXXX 2150", "[unreadable]   4412   2150", "1234. 5678   2150"):
        assert hide_number_rows(row) == "XXXX XXXX 2150", row
    assert hide_number_rows("FEMALE\n0922   [unreadable]   [unreadable]") == "FEMALE\nXXXX XXXX XXXX"
    for row in ("110035", "11/07/2007", "Delhi - 110035", "22000   22000", "22,000.00   22,000.00", "01/11/2026   30/11/2026",
                "Gross Earnings   22000   Deductions   1800", "[unreadable]   [unreadable]   [unreadable]", "XXXX XXXX 6630"):
        assert hide_number_rows(row) == row


def test_a_thin_strip_is_not_a_paper():
    with pytest.raises(UnreadablePhoto, match="too small"):
        out = io.BytesIO()
        Image.new("RGB", (3000, 2)).save(out, "PNG")
        read_photo(out.getvalue())


def test_photos_are_read_one_at_a_time(monkeypatch):
    """Four phone photos at once used more memory than the live server has."""
    at_once, most = [], []

    def recognise(data):
        at_once.append(data)
        most.append(len(at_once))
        time.sleep(0.02)
        at_once.pop()
        return []

    monkeypatch.setattr(photo, "recognise", recognise)
    with ThreadPoolExecutor(4) as people:
        for reading in [people.submit(read_photo, b"") for _ in range(4)]:
            assert isinstance(reading.exception(), UnreadablePhoto)
    assert most == [1, 1, 1, 1]


def pdf_of(*pages):
    """A scanned PDF. A page is a picture of some rows, or an empty sheet."""
    first, *rest = [Image.open(io.BytesIO(photo_of(rows))) if rows else Image.new("RGB", (1000, 1400), "white") for rows in pages]
    out = io.BytesIO()
    first.save(out, "PDF", save_all=True, append_images=rest)
    return out.getvalue()


def test_a_downloaded_aadhaar_is_unlocked_with_the_applicants_details(api, monkeypatch):
    """locked.pdf is a made-up Aadhaar letter with the password POOJ2001, as UIDAI would lock it."""
    monkeypatch.setattr(service, "read_photo", read_photo)
    letter = (Path(__file__).parent / "locked.pdf").read_bytes()
    sid = start(api, "b001", [BUNDLES / "b001" / "salary_slip.txt"])
    d = send(api, sid, ("eaadhaar.pdf", letter)).json()["documents"][-1]
    assert (d["file"], d["status"], d["numberHidden"]) == ("eaadhaar.pdf", "uploaded", True)
    text = workflow.store.get(sid, "operator")["documents"][-1]["text"]
    assert "DOB: 12/04/2001" in text and "110085" in text and "XXXX XXXX 9012" in text
    assert "5678" not in text and "12345" not in text  # the number, the virtual ID and the enrolment number

    sid = start(api, "b003", [BUNDLES / "b003" / "salary_slip.txt"])  # someone else's application
    refused = send(api, sid, ("eaadhaar.pdf", letter))
    assert refused.status_code == 415 and "locked with a password" in refused.json()["error"]["message"]


def test_each_page_of_a_pdf_is_a_paper(api, monkeypatch):
    monkeypatch.setattr(service, "read_photo", lambda data: "Pooja Kumari")
    sid = start(api, "b001", [BUNDLES / "b001" / "aadhaar.txt"])
    names = lambda reply: [d["file"] for d in reply.json()["documents"]]
    assert names(send(api, sid, ("all.pdf", pdf_of(["Bill"], [], ["Salary slip"])))) == ["aadhaar.txt", "all.pdf page 1", "all.pdf page 3"]
    assert names(send(api, sid, ("all.pdf", pdf_of(["Bill"])))) == ["aadhaar.txt", "all.pdf"]  # the same name replaces every page
    assert names(send(api, sid, ("all.pdf", pdf_of(*[["Bill"]] * 11)))) == ["aadhaar.txt"] + [f"all.pdf page {n}" for n in range(1, 12)]
    full = send(api, sid, ("more.pdf", pdf_of(["Bill"])))
    assert full.status_code == 415 and "room for (0 more)" in full.json()["error"]["message"]
    assert "every page is empty" in send(api, sid, ("all.pdf", pdf_of([], []))).json()["error"]["message"]


def test_photos_an_iphone_takes_on_the_page_all_have_one_name(api, monkeypatch):
    monkeypatch.setattr(service, "read_photo", lambda data: "Pooja Kumari")
    sid = start(api, "b001", [BUNDLES / "b001" / "aadhaar.txt"])
    for _ in range(3):
        s = send(api, sid, ("image.jpg", b"")).json()
    assert [d["file"] for d in s["documents"]] == ["aadhaar.txt", "image.jpg", "image 2.jpg", "image 3.jpg"]
    s = send(api, sid, ("aadhaar.txt", b"a corrected copy"), ("आधार कार्ड.jpg", b"")).json()  # and a Hindi name stays as it is
    assert [d["file"] for d in s["documents"]] == ["image.jpg", "image 2.jpg", "image 3.jpg", "aadhaar.txt", "आधार कार्ड.jpg"]


def test_a_fault_in_the_app_is_not_called_offline(api, monkeypatch):
    def broken(data):
        raise RuntimeError("Pooja Kumari")

    sid = start(api, "b001")
    monkeypatch.setattr(service, "read_photo", broken)
    with TestClient(service.app, headers={**HEADERS, "X-Request-Id": "req_1"}, raise_server_exceptions=False) as client:
        r = send(client, sid, ("a.jpg", b""))
    assert (r.status_code, r.json()["error"]["code"], r.json()["error"]["requestId"]) == (500, "INTERNAL", "req_1")
    assert "Pooja" not in r.text


def test_values_the_model_made_up_are_dropped():
    fields = read_specimen((BUNDLES / "b001" / "salary_slip.txt").read_text(encoding="utf-8"))
    smudged = "Pay Slip\nEmployee Name : Pooja Kumari\nGross Earnings   [unreadable]"
    assert drop_unprinted(fields.model_copy(), smudged).monthly_income is None
    assert drop_unprinted(fields.model_copy(), "Pooja Kumari Gross Rs. 22,000").monthly_income == 22000
    assert drop_unprinted(fields.model_copy(), "Puja Kumari Gross Rs. 22,000").name is None
    assert drop_unprinted(fields.model_copy(), "Surname\nKUMARI\nGiven Name\nPOOJA").name == "Pooja Kumari"


FILE_KINDS = {"college_certificate": "school_certificate", "income_tax_return": "other_income_document"}


def test_the_right_document_type_is_kept_for_every_specimen():
    for path in BUNDLES.glob("*/*.txt"):
        stem = re.sub(r"_(\d+|father|november|october)$", "", path.stem)  # salary_slip_father, electricity_bill_2022
        kind = FILE_KINDS.get(stem, stem)
        assert kind in KIND_WORDS, path
        assert printed_kind(kind, mask_aadhaar(path.read_text(encoding="utf-8"))) == kind, path


@pytest.mark.parametrize("path", sorted(PHOTOS.glob("b0*/aadhaar.jpg")), ids=lambda p: p.parent.name)
def test_an_aadhaar_photo_is_known_by_its_number_whatever_the_model_says(path):
    text = mask_aadhaar(read_photo_once(path.read_bytes()))
    assert "aadha" not in text.lower() and "आधार" not in text  # its heading is in Hindi, which the photo reader can't read
    assert {printed_kind(kind, text) for kind in [*KIND_WORDS, "other"]} == {"aadhaar"}


def test_a_number_alone_does_not_make_a_paper_an_aadhaar():
    assert printed_kind("bank_passbook", "SPECIMEN BANK\nDate of Birth: 12/04/2001\nXXXX XXXX 1234") == "bank_passbook"
    assert printed_kind("salary_slip", "[unreadable]\nXXXX XXXX 1234") == "other"
    assert printed_kind("self_declaration", "SELF DECLARATION\nDate of Birth: 12/04/2001\nAadhaar No. XXXX XXXX 1234") == "self_declaration"


def test_a_photo_the_model_takes_for_another_paper(api, monkeypatch):
    """What the live model did on 28 December: it called the Aadhaar photo a self-declaration."""
    def read(text, log_call):
        fields = read_specimen(text)
        return fields.model_copy(update={"doc_type": "self_declaration", "signed": True}) if fields.doc_type == "aadhaar" else fields

    monkeypatch.setattr(workflow, "extract_fields", read)  # its wrong answer is saved, as it was before this was corrected
    for _ in range(2):
        s = check(api, api.post("/v1/samples/in-order").json()["sessionId"])
        assert s["result"]["verdict"] == "READY" and {i["status"] for i in s["result"]["items"]} == {"ok"}


def test_a_photo_without_a_readable_heading_goes_to_a_person(api, monkeypatch):
    monkeypatch.setattr(service, "read_photo", lambda data: "[unreadable]\nPooja Kumari\nDelhi - 110085\nRs. 900")
    monkeypatch.setattr(workflow, "extract_fields", lambda text, log_call: extract.correct(
        read_specimen(text).model_copy(update={"doc_type": "electricity_bill"} if "900" in text else {}), text))
    texts = [p for p in sorted((BUNDLES / "b001").glob("*.txt")) if p.stem != "electricity_bill"]
    sid = start(api, "b001", texts)
    send(api, sid, ("bill.jpg", b""))
    s = check(api, sid)
    d = next(d for d in s["documents"] if d["file"] == "bill.jpg")
    assert d["status"] == "unreadable" and "what kind of paper" in d["problem"]
    assert s["result"]["verdict"] == "NEEDS_HUMAN" and s["approvals"] == []


def test_nobody_can_open_another_users_application(api):
    sid = start(api, "b001")
    approval = check(api, sid)["approvals"][0]["approvalId"]
    assert decide(api, sid, approval).status_code == 200
    api.headers["X-User"] = "someone-else"
    assert api.get(f"/v1/sessions/{sid}").status_code == 404
    assert upload(api, sid, BUNDLES / "b001" / "aadhaar.txt").status_code == 404
    assert decide(api, sid, approval, "reject").status_code == 404
    assert api.post("/v1/turn", json={"sessionId": sid, "input": {"type": "check"}}).status_code == 404
    assert api.get("/v1/sessions").json() == []
    del api.headers["X-User"]
    assert api.get(f"/v1/sessions/{sid}").status_code == 422


@pytest.mark.parametrize("sample, verdict", [("in-order", "READY"), ("wrong-address", "FIX_NEEDED"), ("outside-delhi", "BLOCKED"),
                                             ("income-mismatch", "NEEDS_HUMAN"), ("blurred", "NEEDS_HUMAN")])
def test_samples_give_the_result_they_show(api, sample, verdict):
    s = api.post(f"/v1/samples/{sample}").json()
    assert len(s["documents"]) == 4
    assert check(api, s["sessionId"])["result"]["verdict"] == verdict


def test_specimens_read_ahead_open_without_reading_photos(api, monkeypatch, tmp_path):
    monkeypatch.setattr(service, "READ_SAMPLES", tmp_path / "samples")
    service.read_sample.cache_clear()
    service.save_samples()
    service.read_sample.cache_clear()
    monkeypatch.setattr(service, "read_photo", None)  # calling it would fail
    for sample, verdict in (("in-order", "READY"), ("blurred", "NEEDS_HUMAN")):
        assert check(api, api.post(f"/v1/samples/{sample}").json()["sessionId"])["result"]["verdict"] == verdict
    service.read_sample.cache_clear()


def test_the_model_reads_a_specimen_only_once(api, monkeypatch):
    calls = []
    monkeypatch.setattr(workflow, "extract_fields", lambda text, log_call: calls.append(text) or read_specimen(text))
    for _ in range(2):
        assert check(api, api.post("/v1/samples/in-order").json()["sessionId"])["result"]["verdict"] == "READY"
    assert len(calls) == 4
    assert api.post("/v1/samples/nope").status_code == 404
    check(api, start(api, "b001"))
    check(api, start(api, "b001"))
    assert len(calls) == 12  # an uploaded document is never answered from saved readings


def model_that_replies(*replies):
    """An LLM client that gives these replies in turn. An exception is raised instead of returned."""
    def create(messages, **kwargs):
        reply = replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return SimpleNamespace(
            id="chatcmpl-1", choices=[SimpleNamespace(finish_reason="stop", message=SimpleNamespace(content=reply))],
            usage=SimpleNamespace(prompt_tokens=1000, completion_tokens=100, prompt_tokens_details=SimpleNamespace(cached_tokens=400)))

    replies = list(replies)
    return lambda: SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))


def test_every_model_call_is_logged_with_its_cost_and_nothing_personal(api, monkeypatch):
    monkeypatch.setenv("LLM_MODEL", "openai/gpt-oss-120b")
    monkeypatch.setattr(workflow, "extract_fields", extract.extract_fields)
    slip = read_specimen((BUNDLES / "b001" / "salary_slip.txt").read_text(encoding="utf-8")).model_dump_json()
    monkeypatch.setattr(extract, "client", model_that_replies("not json", slip, OpenAIError("Pooja Kumari")))
    sid = start(api, "b001", [BUNDLES / "b001" / "salary_slip.txt", BUNDLES / "b001" / "aadhaar.txt"])
    r = api.post("/v1/turn", json={"sessionId": sid, "input": {"type": "check"}}, headers={"X-Request-Id": "req_1"})
    assert r.status_code == 202

    calls = workflow.store.calls()[::-1]
    assert [c["error"] for c in calls] == ["INVALID_REPLY", None, "OpenAIError"]
    assert {c["request_id"] for c in calls} == {"req_1"} and {c["session_id"] for c in calls} == {sid}
    # 600 new input tokens at $0.33, 400 cached at $0.17 and 100 output at $0.71 per million
    assert calls[1]["cost_usd"] == pytest.approx((600 * 0.33 + 400 * 0.17 + 100 * 0.71) / 1e6)
    assert calls[2]["cost_usd"] is None and calls[2]["ms"] >= 0
    assert "Pooja" not in json.dumps(calls) and "22,000" not in json.dumps(calls)

    u = api.get("/v1/usage").json()
    assert (u["calls"], u["checks"], u["errors"]) == (3, 1, {"INVALID_REPLY": 1, "OpenAIError": 1})
    assert u["totalCostUsd"] == pytest.approx(2 * calls[1]["cost_usd"]) and u["costPerCheckUsd"] is None


def test_percentile():
    assert [service.percentile(range(1, 101), p) for p in (50, 95)] == [50, 95]
    assert [service.percentile([7], p) for p in (50, 95)] == [7, 7]
    assert service.percentile([], 95) is None


def test_personal_numbers_never_reach_the_server_log():
    line = Redacted(logging.Formatter("%(message)s"))
    try:
        raise ValueError("ABCDE1234F, 1234 5678 9012")
    except ValueError as e:
        record = logging.LogRecord("x", logging.ERROR, "", 0, "call +91 9876543210 or a@b.in about ses_12345678901234ab", None, (type(e), e, e.__traceback__))
    text = line.format(record)
    for personal in ("ABCDE1234F", "5678 9012", "98765", "a@b.in"):
        assert personal not in text
    assert "ses_12345678901234ab" in text  # needed to find the application
