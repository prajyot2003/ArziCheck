"""The agent's private API. Only the web server calls it, and it says which signed-in user is asking.

What happens to an application is in agent/workflow.py, and the assistant is in agent/loop.py. Questions that are not about
one application are answered from the official pages in agent/official.py.
"""
import asyncio
import hmac
import json
import os
import re
import statistics
from collections import Counter
from contextlib import asynccontextmanager
from datetime import date
from functools import cache
from math import ceil
from pathlib import Path
from typing import Annotated, Literal

import yaml
from fastapi import BackgroundTasks, Depends, FastAPI, Header, Request, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, PastDate

from agent import loop, official, sheets, workflow
from agent.extract import mask_aadhaar
from agent.logs import redact_server_logs
from agent.photo import UnreadablePhoto, hide_number_rows, is_unmasked_aadhaar, number_ends, pdf_pages, read_photo
from agent.rules import load_card
from agent.store import tool_calls
from agent.workflow import ApiError, found, new_id, now

DATA = Path(__file__).resolve().parent.parent / "data"
READ_SAMPLES = DATA.parent / "var" / "samples"  # what the photos of the specimens say, read while the online image is built
SAMPLES = {s["id"]: s for s in yaml.safe_load((DATA / "samples.yaml").read_text(encoding="utf-8"))}

MAX_FILES = 12  # a page of a PDF counts as one. Reading a page online takes about 10 seconds, and a request may take 300
MAX_BYTES = {".txt": 50_000, ".jpg": 10_000_000, ".jpeg": 10_000_000, ".png": 10_000_000, ".pdf": 30_000_000}  # accepted files and their size limits


# --- errors: every one reaches the screen as {"error": {code, message, retryable, requestId}} ---

def error_response(request, status, code, message):
    return JSONResponse({"error": {"code": code, "message": message, "retryable": False,
                                   "requestId": request.headers.get("x-request-id")}}, status)


def view(session):
    """What the screen gets: everything except the document text and the fields read from it."""
    card = load_card(session["serviceId"])
    return {
        "sessionId": session["sessionId"],
        "state": session["state"],
        "runId": session["runId"],
        "service": {"id": card["id"], "name": card["name"], "rulesVersion": workflow.rules_version(card),
                    "requirements": [{"id": r["id"], "anyOf": r["any_of"]} for r in card["requirements"]]},
        "applicant": session["applicant"],
        "documents": [{k: d.get(k) for k in ("documentId", "file", "kind", "status", "problem", "numberHidden")}
                      for d in session["documents"]],
        "progress": session["progress"],
        "approvals": session["approvals"],
        "result": session["result"],
        "error": session["error"],
        "entry": session.get("entry"),
        "messages": session.get("messages", []),
        "thinking": session.get("thinking", False),
        "updatedAt": session["updatedAt"],
        "consentAt": session.get("consentAt"),
        "deleteOn": workflow.delete_on(session).isoformat(),
    }


# --- the API ---

async def delete_old_every_hour():
    """The online server sleeps when nobody visits. A daily request (deploy.sh) wakes it just after midnight, so this runs then too."""
    while True:
        try:
            await asyncio.to_thread(workflow.delete_old)
        except Exception as e:  # the database may be away for a moment: the next hour tries again
            workflow.log.error("deleting old applications failed: %s", type(e).__name__)
        await asyncio.sleep(3600)


@asynccontextmanager
async def lifespan(app):
    for name in ("SERVICE_TOKEN", "LLM_BASE_URL", "LLM_API_KEY", "LLM_MODEL"):
        if not os.environ.get(name):
            raise RuntimeError(f"{name} is not set. See .env.example.")
    redact_server_logs()
    for s in workflow.store.all():  # the app may have been stopped in the middle of something
        if s["state"] == "CHECKING":
            workflow.fail(s["sessionId"], s["owner"], "INTERNAL", "The app restarted during this check. Try again.")
        if s.get("thinking") or (s.get("entry") or {}).get("sheet") == "saving":
            with workflow.store.edit(s["sessionId"], s["owner"]) as s:
                s["thinking"] = False
                if s.get("entry"):
                    s["entry"]["sheet"] = "waiting"
    deleting = asyncio.create_task(delete_old_every_hour())
    yield
    deleting.cancel()


def only_the_web_server(request: Request):
    want = f"Bearer {os.environ['SERVICE_TOKEN']}"
    if not hmac.compare_digest(request.headers.get("authorization", "").encode(), want.encode()):
        raise ApiError(401, "UNAUTHORIZED", "Service token missing or wrong.")


User = Annotated[str, Header(alias="x-user", min_length=1)]  # set by the web server from the signed-in session

app = FastAPI(title="ArziCheck agent", lifespan=lifespan, dependencies=[Depends(only_the_web_server)])


@app.exception_handler(ApiError)
def api_error(request, e):
    return error_response(request, e.status, e.code, e.message)


@app.exception_handler(Exception)
def app_error(request, e):
    """A fault in the app itself. The server log still gets the whole trace; without this the screen would say it is offline."""
    return error_response(request, 500, "INTERNAL", "Something in the app went wrong. Try again.")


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
    consent: Literal[True]  # the operator read the notice to the customer, and the customer agreed


class CheckInput(BaseModel):
    type: Literal["check"]


class ApprovalInput(BaseModel):
    type: Literal["approval"]
    approvalId: str
    decision: Literal["approve", "reject"]
    note: Annotated[str, Field(max_length=500)] = ""


class FiledInput(BaseModel):
    type: Literal["filed"]
    filedOn: date


class MessageInput(BaseModel):
    type: Literal["message"]
    text: Annotated[str, Field(max_length=1000, pattern=r"\S")]


class Turn(BaseModel):
    sessionId: str
    input: Annotated[CheckInput | ApprovalInput | FiledInput | MessageInput, Field(discriminator="type")]


@app.get("/v1/health")
def health():
    return {"ok": True}


def add_session(owner, service_id, applicant, documents=(), consent_at=None):
    session = {"sessionId": new_id("ses"), "owner": owner, "serviceId": service_id, "state": "AWAITING_DOCS", "runId": None,
               "applicant": applicant.model_dump(mode="json"), "documents": list(documents), "progress": None,
               "approvals": [], "result": None, "error": None, "entry": None, "messages": [], "thinking": False, "consentAt": consent_at, "updatedAt": now().isoformat(timespec="seconds")}
    workflow.store.add(session)
    return view(session)


@app.post("/v1/sessions", status_code=201)
def create_session(body: NewSession, user: User):
    return add_session(user, body.serviceHint, body.applicant, consent_at=now().isoformat(timespec="seconds"))


@app.get("/v1/sessions")
def list_sessions(user: User):
    """This user's applications, newest first, with just enough to show them in a list."""
    return [{"sessionId": s["sessionId"], "applicant": s["applicant"]["name"], "pin": s["applicant"]["pin"],
             "service": s["serviceId"], "state": s["state"], "documents": len(s["documents"]),
             "verdict": s["result"] and s["result"]["verdict"], "summary": s["result"] and s["result"]["summary"],
             "approval": s["approvals"][0]["status"] if s["approvals"] else None,
             "note": s["approvals"][0]["note"] if s["approvals"] else None, "entry": s.get("entry"), "updatedAt": s["updatedAt"]}
            for s in workflow.store.all(user)]


@app.get("/v1/samples")
def samples():
    """The specimen applications that anyone can open, the public demo included."""
    return [{k: s[k] for k in ("id", "title", "about")} for s in SAMPLES.values()]


@cache  # the photos never change, so each is read once per start
def read_sample(sample_id):
    saved = READ_SAMPLES / f"{sample_id}.json"
    if saved.exists():
        return json.loads(saved.read_text(encoding="utf-8"))
    documents = []
    for path in sorted(p for pattern in SAMPLES[sample_id]["photos"] for p in DATA.glob(pattern)):
        with path.open("rb") as f:
            documents += [{**d, "specimen": True} for d in to_documents(path.name, f)]
    return documents


def save_samples():
    """Read every specimen now. The Dockerfile calls this, because four photos took the small online server up to 50 seconds."""
    READ_SAMPLES.mkdir(parents=True, exist_ok=True)
    for sample_id in SAMPLES:
        (READ_SAMPLES / f"{sample_id}.json").write_text(json.dumps(read_sample(sample_id), ensure_ascii=False), encoding="utf-8")


@app.post("/v1/samples/{sample_id}", status_code=201)
def open_sample(sample_id: str, user: User):
    sample = SAMPLES.get(sample_id)
    if sample is None:
        raise ApiError(404, "NOT_FOUND", "There is no such specimen.")
    form = json.loads((DATA / sample["form"]).read_text(encoding="utf-8"))
    applicant = Applicant(permanentPin=form["applicant"].pop("permanent_pin", None), **form["applicant"])
    documents = [{**d, "documentId": new_id("doc")} for d in read_sample(sample_id)]
    return add_session(user, form["service"], applicant, documents)


@app.get("/v1/sessions/{session_id}")
def get_session(session_id: str, user: User):
    return view(found(workflow.store.get(session_id, user)))


@app.delete("/v1/sessions/{session_id}")
def delete_session(session_id: str, user: User):
    workflow.delete_application(session_id, user)
    return {"deleted": True}


def upload_name(d):
    """The name of the file a document came from. The pages of one PDF share it."""
    return d.get("pdf") or d["file"]


def to_documents(filename, file, session=None):
    """An uploaded file to documents: one, or one for each page of a PDF, because customers' papers are often scanned into one file."""
    name = re.sub(r"[^\w\u0900-\u097f .()-]", "_", filename or "document")[-80:]  # \w leaves out Hindi vowel signs
    kind = os.path.splitext(name)[1].lower()
    if kind not in MAX_BYTES:
        raise ApiError(415, "UNSUPPORTED_FILE", f"{name}: use a PDF, or a JPG or PNG photo. HEIC files can't be read yet.")
    raw = file.read(MAX_BYTES[kind] + 1)
    if len(raw) > MAX_BYTES[kind]:
        raise ApiError(413, "FILE_TOO_LARGE", f"{name}: larger than {MAX_BYTES[kind] // 1000:,} KB.")
    if kind != ".pdf":
        return [to_document(name, raw, photo=kind != ".txt")]
    a, room = session["applicant"], MAX_FILES - sum(upload_name(d) != name for d in session["documents"])
    # UIDAI locks a downloaded Aadhaar with the first 4 letters of the name and the year of birth.
    password = re.sub(r"\s", "", a["name"])[:4].upper() + a["dob"][:4]
    try:
        pages = pdf_pages(raw, password, room)
    except UnreadablePhoto as e:
        raise ApiError(415, "UNSUPPORTED_FILE", f"{name}: {e}.") from None
    return [{**to_document(f"{name} page {n}" if len(pages) > 1 else name, page, photo=True), "pdf": name} for n, page in pages]


def to_document(name, raw, photo):
    """One paper with masked text. A photo is read here and then dropped."""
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
    if photo:
        masked = hide_number_rows(masked)
    if photo and is_unmasked_aadhaar(masked):  # hold it back rather than risk sending a number the masking missed
        masked, problem = "", "the Aadhaar number could not be found and hidden, so this was not used. Upload a masked Aadhaar from myaadhaar.uidai.gov.in"
    return {"documentId": new_id("doc"), "file": name, "photo": photo, "kind": None, "problem": problem,
            "status": "unreadable" if problem else "uploaded", "numberHidden": bool(masked) and masked != text,
            "numberEnds": number_ends(masked), "text": masked or None, "fields": None}


@app.post("/v1/sessions/{session_id}/documents")
def add_documents(session_id: str, files: list[UploadFile], user: User):
    if len(files) > MAX_FILES:
        raise ApiError(413, "TOO_MANY_FILES", f"An application can have at most {MAX_FILES} documents.")
    session = found(workflow.store.get(session_id, user))
    workflow.refuse_without_consent(session)
    workflow.refuse_if_approved(session)  # before spending time on photos
    new = [d for f in files for d in to_documents(f.filename, f.file, session)]
    with workflow.store.edit(session_id, user) as s:
        workflow.reopen(found(s))
        taken = {d["file"] for d in s["documents"]}
        for d in new:  # an iPhone calls every photo taken from a web page image.jpg, so there the same name is another paper
            stem, kind = os.path.splitext(d["file"])
            for n in range(2, MAX_FILES + 2):
                if stem.lower() == "image" and not d.get("pdf") and d["file"] in taken:
                    d["file"] = f"{stem} {n}{kind}"
            taken.add(d["file"])
        names = {upload_name(d) for d in new}
        s["documents"] = [d for d in s["documents"] if upload_name(d) not in names] + new  # same name = corrected copy
        if len(s["documents"]) > MAX_FILES:
            raise ApiError(413, "TOO_MANY_FILES", f"An application can have at most {MAX_FILES} documents.")
        return view(s)


@app.delete("/v1/sessions/{session_id}/documents/{document_id}")
def remove_document(session_id: str, document_id: str, user: User):
    with workflow.store.edit(session_id, user) as s:
        workflow.reopen(found(s))
        s["documents"] = [d for d in s["documents"] if d["documentId"] != document_id]
        return view(s)


@app.post("/v1/turn")
def turn(body: Turn, background: BackgroundTasks, user: User, x_request_id: Annotated[str | None, Header()] = None):
    link = workflow.store.link(user)
    with workflow.store.edit(body.sessionId, user) as s:
        found(s)
        match body.input:
            case CheckInput():
                if s["state"] != "CHECKING":  # a double click gets the run that is already going
                    workflow.begin_check(s)
                    background.add_task(workflow.run_check, body.sessionId, user, x_request_id)
                return JSONResponse(view(s), 202)
            case MessageInput(text=text):
                if s.get("thinking"):
                    raise ApiError(409, "INVALID_TRANSITION", "Wait for the answer to your last question.")
                s.setdefault("messages", []).append({"role": "operator", "text": mask_aadhaar(text), "at": now().isoformat(timespec="seconds")})
                s["thinking"] = True
                background.add_task(loop.answer, body.sessionId, user, x_request_id)
                return JSONResponse(view(s), 202)
            case ApprovalInput(approvalId=approval_id, decision=decision, note=note):
                workflow.decide(s, approval_id, decision, note)
            case FiledInput(filedOn=filed_on):
                workflow.mark_filed(s, filed_on)
        # An approval or a filing date changes the register, so it goes to the operator's sheet next, if they connected one.
        if (s.get("entry") or {}).get("sheet") == "waiting" and link and not link["expired"]:
            s["entry"]["sheet"] = "saving"
            background.add_task(workflow.sync_sheet, user)
        return view(s)


# --- questions about certificates, answered from the official pages ---

class Said(BaseModel):
    role: Literal["operator", "agent"]
    text: Annotated[str, Field(max_length=4000)]


class Question(BaseModel):
    text: Annotated[str, Field(max_length=1000, pattern=r"\S")]
    earlier: Annotated[list[Said], Field(max_length=4)] = []  # the browser keeps the conversation. The server saves none of it


@app.post("/v1/ask")
def ask_about_certificates(body: Question, user: User, x_request_id: Annotated[str | None, Header()] = None):
    run = {"run_id": new_id("ask"), "request_id": x_request_id}
    return {"role": "agent", "at": now().isoformat(timespec="seconds"),
            **official.answer(body.text, [m.model_dump() for m in body.earlier], lambda call: workflow.store.log_call({**call, **run}))}


# --- the operator's Google Sheet ---

class SheetPermission(BaseModel):
    code: str
    redirectUri: str


@app.get("/v1/sheet")
def sheet(user: User):
    return workflow.sheet_status(user)


@app.post("/v1/sheet")
def connect_sheet(body: SheetPermission, user: User):
    """The operator came back from Google's permission page. Make their register sheet and write what is already approved."""
    try:
        workflow.connect_sheet(user, body.code, body.redirectUri)
    except sheets.SheetError as e:
        workflow.log.error("connecting a sheet failed: %s", e)
        raise ApiError(502, "INTEGRATION_FAILED", "Google did not give permission. Try again.") from None
    workflow.sync_sheet(user)
    return workflow.sheet_status(user)


@app.post("/v1/sheet/sync")
def sync_sheet(user: User):
    workflow.sync_sheet(user)
    return workflow.sheet_status(user)


@app.delete("/v1/sheet")
def disconnect_sheet(user: User):
    workflow.disconnect_sheet(user)
    return workflow.sheet_status(user)


# --- speed, cost and errors ---

def percentile(values, p):
    """The value that p percent of the calls stayed at or under."""
    return sorted(values)[ceil(len(values) * p / 100) - 1] if values else None


@app.get("/v1/usage")
def usage():
    """Speed, cost and errors of the latest 1,000 calls to the model and to the tools. The web server shows this to admins only."""
    calls = workflow.store.calls()
    runs = {}
    for c in calls:
        runs.setdefault(c["run_id"], []).append(c)
    checks = {i: run for i, run in runs.items() if not i.startswith("ask_")}  # the others are questions to the assistant
    tools = Counter((c["tool"], c["outcome"]) for c in workflow.store.calls(tool_calls))
    check_ms = [sum(c["ms"] for c in run) for run in checks.values()]
    check_costs = [sum(c["cost_usd"] for c in run) for run in checks.values() if all(c["cost_usd"] is not None for c in run)]
    errors = [c["error"] for c in calls if c["error"]]
    return {
        "calls": len(calls), "checks": len(checks), "questions": len(runs) - len(checks), "errors": {e: errors.count(e) for e in sorted(set(errors))},
        "callMs": {"p50": percentile([c["ms"] for c in calls], 50), "p95": percentile([c["ms"] for c in calls], 95)},
        "checkMs": {"p50": percentile(check_ms, 50), "p95": percentile(check_ms, 95)},
        "totalCostUsd": sum(c["cost_usd"] or 0 for c in calls),
        "costPerCheckUsd": statistics.median(check_costs) if check_costs else None,
        "tools": [{"tool": name, "outcome": outcome, "count": n} for (name, outcome), n in sorted(tools.items())],
        "recent": [{k: c[k] for k in ("at", "purpose", "model", "ms", "input_tokens", "output_tokens", "cost_usd", "error")} for c in calls[:20]],
    }
