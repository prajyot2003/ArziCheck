"""The agent's private API. Only the web server calls it.

It owns the sessions: create one, add documents, run a check in the background, record the operator's approval.
The model only reads documents (agent/extract.py). The verdict comes from plain code (agent/rules.py).
"""
import hmac
import logging
import os
import re
from contextlib import asynccontextmanager
from datetime import datetime
from typing import Annotated, Literal
from uuid import uuid4
from zoneinfo import ZoneInfo

import yaml
from dotenv import load_dotenv
from fastapi import BackgroundTasks, Depends, FastAPI, Request, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from openai import OpenAIError
from pydantic import BaseModel, Field, PastDate, ValidationError

from agent.check import SETTINGS
from agent.extract import extract_fields, mask_aadhaar
from agent.photo import UnreadablePhoto, is_unmasked_aadhaar, read_photo
from agent.rules import check_bundle, load_card
from agent.store import Store

load_dotenv()
log = logging.getLogger("uvicorn.error")
store = Store(os.environ.get("DB_PATH", "var/arzicheck.db"))

MAX_FILES = 8
MAX_BYTES = {".txt": 50_000, ".jpg": 10_000_000, ".jpeg": 10_000_000, ".png": 10_000_000}  # accepted files and their size limits

# A session can only move along these arrows, so a bug can't jump from CHECKING to an approval.
NEXT_STATES = {
    "AWAITING_DOCS": {"CHECKING"},
    "CHECKING": {"RESULT_READY", "FAILED"},
    "RESULT_READY": {"AWAITING_APPROVAL", "AWAITING_DOCS", "CHECKING"},
    "AWAITING_APPROVAL": {"RESULT_READY"},
    "FAILED": {"CHECKING", "AWAITING_DOCS"},
}


# --- errors: every one reaches the screen as {"error": {code, message, retryable, requestId}} ---

class ApiError(Exception):
    def __init__(self, status, code, message):
        self.status, self.code, self.message = status, code, message


def error_response(request, status, code, message):
    return JSONResponse({"error": {"code": code, "message": message, "retryable": False,
                                   "requestId": request.headers.get("x-request-id")}}, status)


# --- sessions ---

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


def is_approved(session):
    return any(a["status"] == "approved" for a in session["approvals"])


def refuse_if_approved(session):
    if is_approved(session):
        raise ApiError(409, "INVALID_TRANSITION", "This application is already approved. Start a new one to check other documents.")


def reopen(session):
    """Before the documents change, drop the old result, because it no longer describes them."""
    refuse_if_approved(session)
    if session["state"] == "AWAITING_APPROVAL":
        move(session, "RESULT_READY")
    if session["state"] != "AWAITING_DOCS":
        move(session, "AWAITING_DOCS")
    session.update(result=None, error=None, approvals=[])


def view(session):
    """What the screen gets: everything except the document text and the fields read from it."""
    card = load_card(session["serviceId"])
    return {
        "sessionId": session["sessionId"],
        "state": session["state"],
        "runId": session["runId"],
        "service": {"id": card["id"], "name": card["name"], "rulesVersion": rules_version(card),
                    "requirements": [{"id": r["id"], "anyOf": r["any_of"]} for r in card["requirements"]]},
        "applicant": session["applicant"],
        "documents": [{k: d.get(k) for k in ("documentId", "file", "kind", "status", "problem", "numberHidden")}
                      for d in session["documents"]],
        "progress": session["progress"],
        "approvals": session["approvals"],
        "result": session["result"],
        "error": session["error"],
        "updatedAt": session["updatedAt"],
    }


# --- the check ---

def rules_version(card):
    return str(card["sources"]["dept"]["fetched"])


def check_result(session, as_of):
    """Run the rules on the fields that were read, and shape the answer as the CheckResult contract."""
    card = load_card(session["serviceId"])
    settings = yaml.safe_load(SETTINGS.read_text(encoding="utf-8"))
    a = session["applicant"]
    form = {"name": a["name"], "dob": a["dob"], "pin": a["pin"], "permanent_pin": a["permanentPin"]}
    docs = [{"file": d["file"], "photo": d.get("photo", False), **d["fields"]} for d in session["documents"] if d["status"] == "read"]
    unread = [f"{d['file']}: {d['problem']}" for d in session["documents"] if d["status"] == "unreadable"]
    got = check_bundle(session["serviceId"], form, as_of, docs, settings, unread)

    status = {"DOC_MISSING": "missing", "UNREADABLE": "unsure"}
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
                   "timeLimitSource": card["sources"]["dept"]["url"]},
        "operatorSettings": settings,
        "sources": [s["url"] for s in card["sources"].values()],
    }


def register_approval(session):
    """The card the operator approves before the application counts as ready to file."""
    result = session["result"]
    return {"approvalId": new_id("apr"), "kind": "register_entry", "status": "pending",
            "noteRequired": result["verdict"] == "NEEDS_HUMAN", "note": None, "decidedAt": None,
            "payload": {"applicant": session["applicant"]["name"], "service": result["serviceId"],
                        "verdict": result["verdict"], "status": "ready_to_file"}}


def run_check(session_id):
    """Runs after the web request has returned. Each document is saved as it is read, so a retry skips the ones already done."""
    try:
        documents = store.get(session_id)["documents"]
        for n, d in enumerate(documents):
            if d["text"]:  # still to be read; an unreadable photo has no text
                try:
                    fields = extract_fields(d["text"]).model_dump(mode="json")
                    d.update(status="read", problem=None, fields=fields, kind=fields["doc_type"], text=None)
                except ValidationError:  # the model's reply never fitted the schema: a person looks at this one
                    d.update(status="unreadable", problem="could not be read")
            with store.edit(session_id) as s:
                s["documents"][n] = d
                s["progress"]["done"] = n + 1
        with store.edit(session_id) as s:
            s["result"] = check_result(s, now().date().isoformat())
            move(s, "RESULT_READY")
            # Nothing to approve while a problem is open. "Unsure" alone can be approved, with a note.
            if not any(i.get("severity") == "block" for i in s["result"]["items"]):
                s["approvals"] = [register_approval(s)]
                move(s, "AWAITING_APPROVAL")
    except Exception as e:
        # Log the type only: the message can quote the document.
        log.error("check on %s failed: %s", session_id, type(e).__name__)
        reading_down = isinstance(e, OpenAIError)
        fail(session_id, "MODEL_UNAVAILABLE" if reading_down else "INTERNAL",
             "The reading service is down or out of quota. Try again in a minute." if reading_down
             else "The check stopped because of an error in the app. Try again.")


def fail(session_id, code, message):
    with store.edit(session_id) as s:
        s["error"] = {"code": code, "message": message, "retryable": True}
        move(s, "FAILED")


# --- the API ---

@asynccontextmanager
async def lifespan(app):
    for name in ("SERVICE_TOKEN", "LLM_BASE_URL", "LLM_API_KEY", "LLM_MODEL"):
        if not os.environ.get(name):
            raise RuntimeError(f"{name} is not set. See .env.example.")
    for s in store.all():
        if s["state"] == "CHECKING":  # the app was stopped in the middle of this check
            fail(s["sessionId"], "INTERNAL", "The app restarted during this check. Try again.")
    yield


def only_the_web_server(request: Request):
    want = f"Bearer {os.environ['SERVICE_TOKEN']}"
    if not hmac.compare_digest(request.headers.get("authorization", "").encode(), want.encode()):
        raise ApiError(401, "UNAUTHORIZED", "Service token missing or wrong.")


app = FastAPI(title="ArziCheck agent", lifespan=lifespan, dependencies=[Depends(only_the_web_server)])


@app.exception_handler(ApiError)
def api_error(request, e):
    return error_response(request, e.status, e.code, e.message)


@app.exception_handler(RequestValidationError)
def bad_request(request, e):
    first = e.errors()[0]
    return error_response(request, 422, "VALIDATION_ERROR", f"{first['loc'][-1]}: {first['msg']}")


Pin = Annotated[str, Field(pattern=r"^[1-9][0-9]{5}$")]


class Applicant(BaseModel):
    name: Annotated[str, Field(min_length=1, max_length=100, pattern=r"\S")]
    dob: PastDate
    pin: Pin                          # present address on the form
    permanentPin: Pin | None = None   # only when it differs from the present address


class NewSession(BaseModel):
    serviceHint: Literal["DL-INCOME"]  # DL-DOMICILE has a rule card, but its screens are not built yet
    applicant: Applicant


class CheckInput(BaseModel):
    type: Literal["check"]


class ApprovalInput(BaseModel):
    type: Literal["approval"]
    approvalId: str
    decision: Literal["approve", "reject"]
    note: Annotated[str, Field(max_length=500)] = ""


class Turn(BaseModel):
    sessionId: str
    input: Annotated[CheckInput | ApprovalInput, Field(discriminator="type")]


@app.post("/v1/sessions", status_code=201)
def create_session(body: NewSession):
    session = {"sessionId": new_id("ses"), "serviceId": body.serviceHint, "state": "AWAITING_DOCS", "runId": None,
               "applicant": body.applicant.model_dump(mode="json"), "documents": [], "progress": None,
               "approvals": [], "result": None, "error": None, "updatedAt": now().isoformat(timespec="seconds")}
    store.add(session)
    return view(session)


@app.get("/v1/sessions/{session_id}")
def get_session(session_id: str):
    return view(found(store.get(session_id)))


def to_document(f):
    """An uploaded file to a document with masked text. A photo is read here and then dropped."""
    name = re.sub(r"[^\w .()-]", "_", f.filename or "document")[-80:]
    kind = os.path.splitext(name)[1].lower()
    if kind not in MAX_BYTES:
        raise ApiError(415, "UNSUPPORTED_FILE", f"{name}: use a JPG or PNG photo. PDF and HEIC files can't be read yet.")
    raw = f.file.read(MAX_BYTES[kind] + 1)
    if len(raw) > MAX_BYTES[kind]:
        raise ApiError(413, "FILE_TOO_LARGE", f"{name}: larger than {MAX_BYTES[kind] // 1000:,} KB.")
    photo = kind != ".txt"
    problem = None
    try:
        text = read_photo(raw) if photo else raw.decode("utf-8")
    except UnreadablePhoto as e:
        text, problem = "", str(e)
    except UnicodeDecodeError:
        raise ApiError(415, "UNSUPPORTED_FILE", f"{name}: not a text file.") from None
    if not photo and not text.strip():
        raise ApiError(415, "UNSUPPORTED_FILE", f"{name}: the file is empty.")
    masked = mask_aadhaar(text)  # the full number is never stored
    if photo and is_unmasked_aadhaar(masked):  # hold it back rather than risk sending a number the masking missed
        masked, problem = "", "the Aadhaar number could not be found and hidden, so this was not used. Upload a masked Aadhaar from myaadhaar.uidai.gov.in"
    return {"documentId": new_id("doc"), "file": name, "photo": photo, "kind": None, "problem": problem,
            "status": "unreadable" if problem else "uploaded", "numberHidden": bool(masked) and masked != text,
            "text": masked or None, "fields": None}


@app.post("/v1/sessions/{session_id}/documents")
def add_documents(session_id: str, files: list[UploadFile]):
    if len(files) > MAX_FILES:
        raise ApiError(413, "TOO_MANY_FILES", f"An application can have at most {MAX_FILES} documents.")
    refuse_if_approved(found(store.get(session_id)))  # before spending time on photos
    new = [to_document(f) for f in files]
    with store.edit(session_id) as s:
        reopen(found(s))
        names = {d["file"] for d in new}
        s["documents"] = [d for d in s["documents"] if d["file"] not in names] + new  # same name = corrected copy
        if len(s["documents"]) > MAX_FILES:
            raise ApiError(413, "TOO_MANY_FILES", f"An application can have at most {MAX_FILES} documents.")
        return view(s)


@app.delete("/v1/sessions/{session_id}/documents/{document_id}")
def remove_document(session_id: str, document_id: str):
    with store.edit(session_id) as s:
        reopen(found(s))
        s["documents"] = [d for d in s["documents"] if d["documentId"] != document_id]
        return view(s)


@app.post("/v1/turn")
def turn(body: Turn, background: BackgroundTasks):
    with store.edit(body.sessionId) as s:
        found(s)
        if body.input.type == "approval":
            decide(s, body.input)
            return view(s)
        if s["state"] == "CHECKING":  # a double click gets the run that is already going
            return JSONResponse(view(s), 202)
        refuse_if_approved(s)
        if not s["documents"]:
            raise ApiError(422, "VALIDATION_ERROR", "Add at least one document first.")
        move(s, "CHECKING")
        s.update(runId=new_id("run"), result=None, error=None, approvals=[],
                 progress={"step": "read_document", "done": 0, "total": len(s["documents"])})
        background.add_task(run_check, body.sessionId)
        return JSONResponse(view(s), 202)


def decide(session, answer):
    """Record the operator's decision on the open approval card. A repeat of the same decision changes nothing."""
    approval = next((a for a in session["approvals"] if a["approvalId"] == answer.approvalId), None)
    status = {"approve": "approved", "reject": "rejected"}[answer.decision]
    if approval is None or approval["status"] not in ("pending", status):
        raise ApiError(409, "INVALID_TRANSITION", "This approval is no longer open. Reload the application.")
    if approval["status"] == status:
        return
    if status == "approved" and approval["noteRequired"] and not answer.note.strip():
        raise ApiError(422, "VALIDATION_ERROR", "Write what you checked by hand before approving.")
    move(session, "RESULT_READY")
    approval.update(status=status, note=answer.note.strip() or None, decidedAt=session["updatedAt"])


@app.get("/v1/register")
def register():
    """Applications a person has approved as ready to file."""
    return [{"sessionId": s["sessionId"], **a["payload"], "note": a["note"], "approvedAt": a["decidedAt"]}
            for s in store.all() for a in s["approvals"] if a["status"] == "approved"]
