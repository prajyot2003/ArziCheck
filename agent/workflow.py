"""What happens to an application: its states, the check, the operator's approval and the register.

The model only reads documents (agent/extract.py). The verdict comes from plain code (agent/rules.py).
Both the web API (agent/service.py) and the assistant's tools (agent/loop.py) go through the functions here.
"""
import logging
import os
import threading
from collections import defaultdict
from datetime import date, datetime, timedelta
from uuid import uuid4
from zoneinfo import ZoneInfo

import yaml
from dotenv import load_dotenv
from openai import OpenAIError
from pydantic import ValidationError

from agent import sheets
from agent.check import SETTINGS
from agent.extract import DocFields, correct, extract_fields, reading_key
from agent.rules import check_bundle, load_card
from agent.store import Store

load_dotenv()
log = logging.getLogger("uvicorn.error")
store = Store(os.environ.get("DATABASE_URL") or "sqlite:///var/app.db")
KEEP_DAYS = 7  # the notice read to the customer (web/src/New.tsx) promises this number

# A session can only move along these arrows, so a bug can't jump from CHECKING to an approval.
NEXT_STATES = {
    "AWAITING_DOCS": {"CHECKING"},
    "CHECKING": {"RESULT_READY", "FAILED"},
    "RESULT_READY": {"AWAITING_APPROVAL", "AWAITING_DOCS", "CHECKING", "SUBMITTED"},
    "AWAITING_APPROVAL": {"RESULT_READY", "SUBMITTED"},
    "SUBMITTED": {"SUBMITTED"},  # filed on the government portal; the date can still be corrected
    "FAILED": {"CHECKING", "AWAITING_DOCS"},
}


class ApiError(Exception):
    """A refusal that the operator, or the assistant, can act on."""
    def __init__(self, status, code, message):
        self.status, self.code, self.message = status, code, message


def now():
    return datetime.now(ZoneInfo("Asia/Kolkata"))


def new_id(prefix):
    return f"{prefix}_{uuid4().hex[:16]}"


def move(session, state):
    if state not in NEXT_STATES[session["state"]]:
        raise ApiError(409, "INVALID_TRANSITION", f"This can't be done while the application is {session['state']}.")
    session["state"] = state
    session["updatedAt"] = now().isoformat(timespec="seconds")


def found(session):
    if session is None:
        raise ApiError(404, "SESSION_NOT_FOUND", "This application was not found. Start a new one.")
    return session


def refuse_if_approved(session):
    if session.get("entry"):
        raise ApiError(409, "INVALID_TRANSITION", "This application is already approved. Start a new one to check other documents.")


def reopen(session):
    """Before the documents change, drop the old result, because it no longer describes them."""
    refuse_if_approved(session)
    if session["state"] == "AWAITING_APPROVAL":
        move(session, "RESULT_READY")
    if session["state"] != "AWAITING_DOCS":
        move(session, "AWAITING_DOCS")
    session.update(result=None, error=None, approvals=[], updatedAt=now().isoformat(timespec="seconds"))


# --- consent and deletion ---

def refuse_without_consent(session):
    """Papers may be added only after the customer agreed. A specimen has no customer, so it takes no papers at all."""
    if not session.get("consentAt"):
        raise ApiError(403, "CONSENT_NEEDED", "Papers can only be added after the customer has agreed. Start a new application and read the notice to them.")


def delete_on(session):
    """The day an application is deleted: a week after its last change or, once it is filed, a week after the certificate is due."""
    last = (session.get("entry") or {}).get("dueOn") or session["updatedAt"][:10]
    return date.fromisoformat(last) + timedelta(days=KEEP_DAYS)


def in_use(session):
    """Something is still running that will write to this application."""
    return session["state"] == "CHECKING" or session.get("thinking") or (session.get("entry") or {}).get("sheet") == "saving"


def delete_application(session_id, owner):
    """The customer changed their mind, or the operator is done with it. A row in the operator's own Google Sheet stays."""
    with store.edit(session_id, owner) as s:
        if in_use(found(s)):
            raise ApiError(409, "INVALID_TRANSITION", "ArziCheck is still working on this application. Try again in a moment.")
        s.clear()


def delete_old():
    """Delete every application whose day has come."""
    def is_old(session):
        return delete_on(session) <= now().date() and not in_use(session)

    gone = 0
    for old in filter(is_old, store.all()):
        with store.edit(old["sessionId"], old["owner"]) as s:
            if s and is_old(s):  # it may have changed since the list was made
                s.clear()
                gone += 1
    if gone:
        log.info("deleted %d old applications", gone)


# --- the check ---

def rules_version(card):
    return str(max(s["fetched"] for s in card["sources"].values()))


def check_result(session, as_of):
    """Run the rules on the fields that were read, and shape the answer as the CheckResult contract."""
    card = load_card(session["serviceId"])
    settings = yaml.safe_load(SETTINGS.read_text(encoding="utf-8"))
    a = session["applicant"]
    form = {"name": a["name"], "dob": a["dob"], "pin": a["pin"], "permanent_pin": a["permanentPin"]}
    docs = [{"file": d["file"], "photo": d.get("photo", False), "number_ends": d.get("numberEnds", []), "pdf": d.get("pdf"), **d["fields"]}
            for d in session["documents"] if d["status"] == "read"]
    unread = [f"{d['file']}: {d['problem']}" for d in session["documents"] if d["status"] == "unreadable"]
    got = check_bundle(session["serviceId"], form, as_of, docs, settings, unread)

    status = {"DOC_MISSING": "missing", "UNREADABLE": "unsure", "SIDE_MISSING": "unsure"}
    items = [{"requirementId": p["requirement"], "status": "ok", "evidence": p["message"]} for p in got["passed"]]
    items += [{"requirementId": i["requirement"], "status": status.get(i["code"], "issue"), "issueCode": i["code"],
               "severity": i["severity"], "evidence": i["message"], "fix": i["fix"]} for i in got["issues"]]
    order = [r["id"] for r in card["requirements"]] + ["all_documents"]
    items.sort(key=lambda i: order.index(i["requirementId"]))
    return {
        "serviceId": card["id"],
        "rulesVersion": rules_version(card),
        "asOf": as_of,
        "verdict": got["verdict"],
        "items": items,
        "summary": {s: sum(i["status"] == s for i in items) for s in ("ok", "issue", "missing", "unsure")},
        "office": {"applyAt": card["apply_at"], "timeLimitDays": card["time_limit_days"],
                   "timeLimitSource": card["sources"]["edistrict"]["url"]},
        "operatorSettings": settings,
        "sources": [s["url"] for s in card["sources"].values()],
    }


def new_approval(kind, payload, note_required=False):
    """A card that waits for the operator. Nothing it describes happens until they approve it."""
    return {"approvalId": new_id("apr"), "kind": kind, "status": "pending", "noteRequired": note_required,
            "note": None, "decidedAt": None, "decidedBy": None, "payload": payload}


def read_fields(d, log_call):
    """The model reads a specimen once. After that its saved answer is used, so the public demo doesn't use up the quota."""
    if not d.get("specimen"):
        return extract_fields(d["text"], log_call).model_dump(mode="json")
    key = reading_key(d["text"])
    fields = store.reading(key)
    if fields is None:
        fields = extract_fields(d["text"], log_call).model_dump(mode="json")
        store.save_reading(key, fields)
    # A saved answer outlives the code that corrected it, so correct it again with today's code.
    return correct(DocFields.model_validate(fields), d["text"]).model_dump(mode="json")


def read_document(d, log_call):
    """Read one document into fields, unless that is already done. An unreadable photo has no text, so it is left alone."""
    if d["text"]:
        try:
            fields = read_fields(d, log_call)
            if d.get("photo") and fields["doc_type"] == "other":  # don't call its requirement missing: the paper may be right here
                d.update(status="unreadable", text=None,
                         problem="could not tell what kind of paper this is. Take it again with the heading in focus, or remove it")
            else:
                d.update(status="read", problem=None, fields=fields, kind=fields["doc_type"], text=None)
        except ValidationError:  # the model's reply never fitted the schema: a person looks at this one
            d.update(status="unreadable", problem="could not be read")


def begin_check(session):
    refuse_if_approved(session)
    if not session["documents"]:
        raise ApiError(422, "VALIDATION_ERROR", "Add at least one document first.")
    move(session, "CHECKING")
    session.update(runId=new_id("run"), result=None, error=None, approvals=[],
                   progress={"step": "read_document", "done": 0, "total": len(session["documents"])})


def run_check(session_id, owner, request_id):
    """The check itself, after begin_check. Each document is saved as it is read, so a retry skips the ones already done."""
    try:
        session = store.get(session_id, owner)

        def log_call(call):
            store.log_call({**call, "session_id": session_id, "run_id": session["runId"], "request_id": request_id})

        for n, d in enumerate(session["documents"]):
            read_document(d, log_call)
            with store.edit(session_id, owner) as s:
                s["documents"][n] = d
                s["progress"]["done"] = n + 1
        with store.edit(session_id, owner) as s:
            result = s["result"] = check_result(s, now().date().isoformat())
            move(s, "RESULT_READY")
            # Nothing to approve while a problem is open. "Unsure" alone can be approved, with a note.
            if not any(i.get("severity") == "block" for i in result["items"]):
                payload = {"applicant": s["applicant"]["name"], "service": result["serviceId"], "verdict": result["verdict"],
                           "status": "ready_to_file"}
                s["approvals"] = [new_approval("register_entry", payload, note_required=result["verdict"] == "NEEDS_HUMAN")]
                move(s, "AWAITING_APPROVAL")
    except Exception as e:
        # Log the type only: the message can quote the document.
        log.error("check on %s failed: %s", session_id, type(e).__name__)
        reading_down = isinstance(e, OpenAIError)
        fail(session_id, owner, "MODEL_UNAVAILABLE" if reading_down else "INTERNAL",
             "The reading service is down or out of quota. Try again in a minute." if reading_down
             else "The check stopped because of an error in the app. Try again.")


def fail(session_id, owner, code, message):
    with store.edit(session_id, owner) as s:
        s["error"] = {"code": code, "message": message, "retryable": True}
        move(s, "FAILED")


# --- approval and the register ---

def decide(session, approval_id, decision, note=""):
    """Record the operator's decision on an open approval card. A repeat of the same decision changes nothing."""
    approval = next((a for a in session["approvals"] if a["approvalId"] == approval_id), None)
    status = {"approve": "approved", "reject": "rejected"}[decision]
    if approval is None or approval["status"] not in ("pending", status):
        raise ApiError(409, "INVALID_TRANSITION", "This approval is no longer open. Reload the application.")
    if approval["status"] == status:
        return
    note = note.strip() or None
    if status == "approved" and approval["noteRequired"] and not note:
        raise ApiError(422, "VALIDATION_ERROR", "Write what you checked by hand before approving.")
    move(session, "RESULT_READY")
    approval.update(status=status, note=note, decidedAt=session["updatedAt"], decidedBy=session["owner"])
    if status == "approved" and approval["kind"] == "register_entry":
        session["entry"] = {**approval["payload"], "approvedAt": session["updatedAt"], "note": note,
                            "filedOn": None, "dueOn": None, "sheet": "waiting"}
    elif status == "approved":
        mark_filed(session, date.fromisoformat(approval["payload"]["filedOn"]))


def filing_entry(session, filed_on):
    """What the register will say once this approved application is filed. Code works out the due date, never the model."""
    if not session.get("entry"):
        raise ApiError(409, "INVALID_TRANSITION", "Approve the application first. Only an approved one can be marked as filed.")
    if not date.fromisoformat(session["entry"]["approvedAt"][:10]) <= filed_on <= now().date():
        raise ApiError(422, "VALIDATION_ERROR", "The filing date must be between the day of approval and today.")
    due = filed_on + timedelta(days=load_card(session["serviceId"])["time_limit_days"])
    return {"status": "filed", "filedOn": filed_on.isoformat(), "dueOn": due.isoformat()}


def mark_filed(session, filed_on):
    entry = filing_entry(session, filed_on)
    move(session, "SUBMITTED")
    session["entry"].update(entry, sheet="waiting")
    session["approvals"] = [a for a in session["approvals"] if a["status"] != "pending"]  # a card that asked for this has nothing left to ask


def deadline(session):
    due = date.fromisoformat(session["entry"]["dueOn"])
    days = (due - now().date()).days
    return {"filedOn": session["entry"]["filedOn"], "dueOn": due.isoformat(), "daysLeft": days, "overdue": days < 0}


# --- the operator's Google Sheet ---

COLUMNS = ["ArziCheck ID", "Applicant", "Certificate", "Status", "Approved on", "Filed on", "Due by", "Note"]
sheet_locks = defaultdict(threading.Lock)  # one write at a time for each operator, so a row is never added twice


def sheet_row(session):
    e = session["entry"]
    return [session["sessionId"], e["applicant"], load_card(e["service"])["name"], {"ready_to_file": "Ready to file", "filed": "Filed"}[e["status"]],
            e["approvedAt"][:10], e["filedOn"] or "", e["dueOn"] or "", e["note"] or ""]


def sheet_status(owner):
    """What the screen shows about the operator's Google Sheet. The permission itself never leaves the server."""
    link = store.link(owner) or {}
    return {"available": sheets.available(), "connected": bool(link), "expired": link.get("expired", False), "url": link.get("url"),
            "waiting": sum(bool(s.get("entry")) and s["entry"]["sheet"] != "saved" for s in store.all(owner))}


def connect_sheet(owner, code, redirect_uri):
    """Keep the permission Google just gave. Someone who reconnects goes on with the sheet they had."""
    token = sheets.exchange_code(code, redirect_uri)
    with sheet_locks[owner]:
        store.save_link(owner, {"sheetId": None, "url": None, **(store.link(owner) or {}), "token": sheets.lock(token), "expired": False})


def disconnect_sheet(owner):
    """Give the permission back to Google and forget it. The sheet stays in the operator's Drive."""
    with sheet_locks[owner]:
        link = store.link(owner)
        store.drop_link(owner)
    if link and not link["expired"]:
        sheets.revoke(sheets.unlock(link["token"]))


def set_sheet_state(session, state):
    """Only while the entry is still the one that was written. If it changed in the meantime, it needs another write."""
    with store.edit(session["sessionId"], session["owner"]) as s:
        if s and {**s["entry"], "sheet": None} == {**session["entry"], "sheet": None}:  # it may have been deleted meanwhile
            s["entry"]["sheet"] = state


def sync_sheet(owner):
    """Write every register entry that isn't in the operator's sheet yet. What can't be written stays "waiting" for another try."""
    with sheet_locks[owner]:
        link = store.link(owner)
        if not link or link["expired"]:
            return
        entries = [s for s in reversed(store.all(owner)) if s.get("entry")]  # oldest first
        todo = [s for s in entries if s["entry"]["sheet"] != "saved"]
        try:
            if not todo and link["sheetId"]:
                return
            token = sheets.access_token(sheets.unlock(link["token"]))
            if not link["sheetId"] or not sheets.exists(token, link["sheetId"]):  # a new sheet gets every row
                link["sheetId"], link["url"] = sheets.create(token, "ArziCheck register", COLUMNS)
                store.save_link(owner, link)
                todo = entries
            for s in todo:
                sheets.save_row(token, link["sheetId"], sheet_row(s))
                set_sheet_state(s, "saved")
        except sheets.SignInExpired:
            store.save_link(owner, {**link, "expired": True})
        except sheets.SheetError as e:
            log.error("writing to the sheet failed: %s", e)
        finally:
            for s in store.all(owner):
                if s.get("entry") and s["entry"]["sheet"] == "saving":
                    set_sheet_state(s, "waiting")
