"""The register in Google Sheets, against tests/fake_google.py. Nothing here reaches Google."""
import json
from datetime import timedelta

import httpx
import pytest

from agent import sheets, workflow
from tests.fake_google import FakeGoogle
from tests.test_service import api, check, decide, start  # noqa: F401 (api is a fixture)


@pytest.fixture
def google(monkeypatch):
    fake = FakeGoogle()
    monkeypatch.setenv("GOOGLE_CLIENT_ID", "our-app")
    monkeypatch.setenv("GOOGLE_CLIENT_SECRET", "secret")
    monkeypatch.setattr(httpx, "request", fake.request)
    monkeypatch.setattr(sheets.time, "sleep", lambda s: None)
    return fake


def connect(api):
    return api.post("/v1/sheet", json={"code": "c", "redirectUri": "https://app/callback"})


def approve(api, bundle="b001"):
    sid = start(api, bundle)
    decide(api, sid, check(api, sid)["approvals"][0]["approvalId"], note="Read it on paper")
    return sid


def entry(api, sid):
    return api.get(f"/v1/sessions/{sid}").json()["entry"]


def file_today(api, sid, days=0):
    day = (workflow.now().date() - timedelta(days=days)).isoformat()
    return api.post("/v1/turn", json={"sessionId": sid, "input": {"type": "filed", "filedOn": day}})


def test_approving_adds_a_row_and_filing_updates_it(api, google):
    s = connect(api).json()
    assert (s["connected"], s["expired"], s["waiting"], s["url"]) == (True, False, 0, "https://docs.google.com/spreadsheets/d/sheet-1/edit")
    sid = approve(api)
    today = workflow.now().date()
    assert google.sheets["sheet-1"] == [workflow.COLUMNS, [sid, "Pooja Kumari", "Income Certificate", "Ready to file",
                                                           today.isoformat(), "", "", "Read it on paper"]]
    assert entry(api, sid)["sheet"] == "saved"

    s = file_today(api, sid).json()
    due = (today + timedelta(days=14)).isoformat()
    assert (s["state"], s["entry"]["status"], s["entry"]["dueOn"], s["entry"]["sheet"]) == ("SUBMITTED", "filed", due, "saving")
    [_, row] = google.sheets["sheet-1"]  # the same row, not a second one
    assert row[3:7] == ["Filed", today.isoformat(), today.isoformat(), due]


def test_nothing_is_written_before_a_person_approves(api, google):
    connect(api)
    sid = start(api, "b001")
    check(api, sid)
    assert google.sheets["sheet-1"] == [workflow.COLUMNS]
    assert file_today(api, sid).status_code == 409
    decide(api, sid, api.get(f"/v1/sessions/{sid}").json()["approvals"][0]["approvalId"], "reject")
    assert google.sheets["sheet-1"] == [workflow.COLUMNS]


def test_filing_date_must_make_sense(api, google):
    sid = approve(api)
    assert file_today(api, sid, days=-1).status_code == 422  # tomorrow
    assert file_today(api, sid, days=365).status_code == 422  # before it was approved
    assert entry(api, sid)["status"] == "ready_to_file"


def test_busy_google_is_tried_again_and_a_lost_answer_never_doubles_a_row(api, google):
    connect(api)
    #                  token, exists, read ids, write (saved, but the answer is lost), then busy twice
    google.problems = [503, None, 429, None, None, "lost", 500]
    sid = approve(api)
    assert [r[0] for r in google.sheets["sheet-1"]] == ["ArziCheck ID", sid]
    assert entry(api, sid)["sheet"] == "saved"


def test_google_down_keeps_the_row_for_later(api, google):
    connect(api)
    google.problems = [503] * sheets.TRIES
    sid = approve(api)
    assert len(google.sheets["sheet-1"]) == 1 and entry(api, sid)["sheet"] == "waiting"
    assert api.get("/v1/sheet").json()["waiting"] == 1
    assert api.post("/v1/sheet/sync").json()["waiting"] == 0
    assert [r[0] for r in google.sheets["sheet-1"]] == ["ArziCheck ID", sid]


def test_expired_permission_waits_for_a_reconnect(api, google):
    connect(api)
    google.token = "refresh-2"  # the saved one no longer works
    sid = approve(api)
    s = api.get("/v1/sheet").json()
    assert (s["connected"], s["expired"], s["waiting"]) == (True, True, 1)
    google.requests.clear()
    approve(api)
    assert google.requests == []  # no point in asking again until they reconnect
    s = connect(api).json()
    assert (s["expired"], s["waiting"]) == (False, 0)
    assert list(google.sheets) == ["sheet-1"] and google.sheets["sheet-1"][1][0] == sid and len(google.sheets["sheet-1"]) == 3


def test_what_was_approved_before_connecting_is_written_too(api, google):
    first, second = approve(api), approve(api)
    assert google.requests == []
    connect(api)
    assert [r[0] for r in google.sheets["sheet-1"]] == ["ArziCheck ID", first, second]


def test_a_deleted_sheet_is_made_again_with_every_row(api, google):
    connect(api)
    first = approve(api)
    del google.sheets["sheet-1"]
    google.sheets["other"] = []
    second = approve(api)
    assert [r[0] for r in google.sheets["sheet-2"]] == ["ArziCheck ID", first, second]
    assert api.get("/v1/sheet").json()["url"].endswith("/sheet-2/edit")


def test_a_change_during_the_write_is_written_as_well(api, google, monkeypatch):
    connect(api)
    save_row = sheets.save_row

    def slow(token, sheet_id, row):
        save_row(token, sheet_id, row)
        if row[3] == "Ready to file":  # the operator presses "Filed" before this write is marked as saved
            with workflow.store.edit(row[0], "operator") as s:
                workflow.mark_filed(s, workflow.now().date())

    monkeypatch.setattr(sheets, "save_row", slow)
    sid = approve(api)
    assert entry(api, sid)["sheet"] == "waiting"  # not "saved", because the sheet still says "Ready to file"
    api.post("/v1/sheet/sync")
    assert google.sheets["sheet-1"][1][3] == "Filed" and entry(api, sid)["sheet"] == "saved"


def test_permission_refused_or_taken_back(api, google):
    google.scope = "openid"  # the box was not ticked
    assert connect(api).status_code == 502
    assert api.get("/v1/sheet").json()["connected"] is False
    google.scope = sheets.SCOPE
    connect(api)
    assert api.delete("/v1/sheet").json()["connected"] is False
    assert google.token is None and "sheet-1" in google.sheets  # given back to Google, and the sheet stays with the operator


def test_the_permission_is_encrypted_and_never_shown(api, google, monkeypatch):
    shown = connect(api).text
    saved = json.dumps(workflow.store.link("operator"))
    assert "refresh-1" not in shown and "refresh-1" not in saved and "token" not in shown
    assert sheets.unlock(workflow.store.link("operator")["token"]) == "refresh-1"
    monkeypatch.setenv("GOOGLE_CLIENT_SECRET", "a new one")
    api.post("/v1/sheet/sync")
    approve(api)
    assert api.get("/v1/sheet").json()["expired"] is True  # can't be read any more, so ask them to connect again


def test_each_operator_has_their_own_sheet(api, google):
    connect(api)
    sid = approve(api)
    api.headers["X-User"] = "someone-else"
    assert api.get("/v1/sheet").json()["connected"] is False
    connect(api)
    assert google.sheets == {"sheet-1": google.sheets["sheet-1"], "sheet-2": [workflow.COLUMNS]}
    assert google.sheets["sheet-1"][1][0] == sid
