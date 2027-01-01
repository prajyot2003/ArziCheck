# ArziCheck

[![CI](https://github.com/prajyot2003/ArziCheck/actions/workflows/ci.yml/badge.svg)](https://github.com/prajyot2003/ArziCheck/actions/workflows/ci.yml)

ArziCheck checks a Delhi Income or Domicile Certificate application before a cyber café or CSC operator files it on [e-District](https://edistrict.delhigovt.nic.in/), so it doesn't come back with a deficiency memo.

**Status:** the income certificate works end to end with specimen photos and text, on your own computer or [online](docs/deploy.md). The Google Sheets register, the assistant and the [certificate chat](#the-certificate-chat) have been tested against stand-ins, not yet with a real Google account or the live model. Domicile has rules and test cases but no screens yet. See [Not built yet](#not-built-yet).

## How it works

1. **Ask.** The operator reads a short notice to the customer in Hindi. Without the customer's yes, no papers can be added.
2. **Read.** The app itself reads the text in a photo or a PDF (`agent/photo.py`). Aadhaar and other long numbers are masked, then only the text goes to an LLM, which returns typed fields (document type, name, date of birth, PIN code, dates, income, signature, attestation). The reply must fit a JSON schema and is validated with Pydantic. Any name, PIN code, amount or year that isn't in the text is dropped, and so is a document type that the text doesn't support. See `agent/extract.py`.
3. **Check.** Plain Python rules compare those fields with the rule card for the service. The LLM never decides the verdict. See `agent/rules.py` and `data/rules/`.
4. **Report.** A verdict and a checklist. Each problem names its requirement, the document it came from and what to do about it.
5. **Approve.** A person approves the checklist before the application counts as ready to file. Approval stays closed while a problem is open, and needs a note when something couldn't be read. ArziCheck never files anything itself.
6. **File and follow up.** The operator files it on e-District and records the date. ArziCheck works out when the certificate is due and keeps a row for it in the operator's own Google Sheet.

At any point the operator can [ask the assistant](#the-assistant) about the open application, or ask a [general question about certificates](#the-certificate-chat) on the first page.

```
React (web/src)  ->  Express (web/server.js)  ->  Python agent (agent/service.py)  ->  LLM
  screens              sign-in, limits, /api         photo text, masking, rules,       reads masked text,
                                                     tools for the assistant           answers questions
                                                          |              |
                                                          v              v
                                          SQLite here, Postgres online   the operator's Google Sheet
```

| Verdict | Meaning |
|---|---|
| READY | No problems found |
| FIX_NEEDED | At least one problem the citizen can fix |
| BLOCKED | Can't apply in Delhi (address outside Delhi) |
| NEEDS_HUMAN | Something needed for a check couldn't be read |

## Quick start

Needs Python 3.12+ and Node 22.12+.

```bash
cp .env.example .env     # add your API key
./run.sh                 # installs, builds and starts the app at http://localhost:3000
```

Choose **Use on this computer** and open one of the specimen applications. To add documents yourself, start an application with the name, date of birth and PIN code from `data/bundles/b004/form.json`, then upload the four photos in `data/photos/b004` (or that bundle's `.txt` files). The check uses one LLM request per document.

To put it online, follow [docs/deploy.md](docs/deploy.md).

The checker also runs without the app:

```bash
source .venv/bin/activate
python -m pytest                           # agent tests and privacy scan, no API key needed
(cd web && npm test)                       # sign-in and access tests
python -m agent.check data/bundles/b002    # check one application
python -m evals.run v0                     # score every case, saves evals/results/v0.json
python -m evals.journeys v1                # score the assistant on 14 conversations, about 35 LLM requests
```

## Layout

| Path | What it holds |
|---|---|
| `agent/extract.py` | One LLM call per document, schema-validated fields |
| `agent/photo.py` | Reads the text in a photo or a PDF on this computer, or says it can't |
| `agent/rules.py` | Rule checks, issue codes and the verdict |
| `agent/check.py` | Reads a bundle, runs both steps, prints the problems |
| `agent/service.py` | The agent's API |
| `agent/workflow.py` | What can happen to an application: check, approval, filing, its row in the sheet |
| `agent/loop.py` | The assistant: its prompt, its tools, and the loop that runs them |
| `agent/official.py` | The certificate chat: searches the notes on the official pages and answers from them |
| `agent/sheets.py` | Google Sheets: permission, retries, one row for each application |
| `agent/store.py` | Saves sessions and the logs of model and tool calls: SQLite (`var/app.db`), or Postgres when `DATABASE_URL` is set |
| `agent/logs.py` | Hides personal numbers in the server log |
| `web/server.js` | Express gateway: serves the screens, checks who may do what and passes `/api` calls to the agent |
| `web/auth.js` | Sign-in with Google, the demo, or this computer |
| `web/src/` | React screens |
| `run.sh` | Starts the app on this computer |
| `Dockerfile`, `start.sh` | The container with both servers |
| `deploy.sh` | Puts the container on Google Cloud Run |
| `.github/workflows/ci.yml` | Runs every test and starts the container on each push |
| `data/rules/` | Rule cards written from the official Delhi pages |
| `data/official.yaml` | Notes on the official pages, each with its link and the day it was read |
| `data/words.yaml` | Hindi and Hinglish words for the words in those notes |
| `data/fixes.yaml` | What to do about each issue code |
| `data/operator_settings.yaml` | What the operator's SDM office accepts |
| `data/bundles/` | Specimen applications with fictional names |
| `data/samples.yaml` | The specimens anyone can open to practise |
| `data/photos/` | Practice photos of some specimens, and one blurred one |
| `tools/make_photos.py` | Makes practice photos from a bundle |
| `evals/cases.json` | Expected verdict and issues for each bundle |
| `evals/run.py` | Scores the checker; results go to `evals/results/` |
| `evals/journeys.yaml`, `evals/journeys.py` | Conversations with the assistant, and what must be true after each |
| `evals/questions.yaml`, `evals/questions.py` | Questions for the certificate chat, and the notes that answer them |
| `tests/`, `web/server.test.js` | Rules, labelled income cases, API, assistant, sheet, sign-in and privacy scan. None of them call the LLM or Google |
| `docs/deploy.md` | Going online: what to set up, release, roll back, change keys |
| `docs/plan.md` | The 3-week build plan: discovery, scope, architecture, agent design, evals and day-by-day schedule |

More on the data, privacy rules and adding cases in [data/README.md](data/README.md).

## The assistant

A question starts a loop: the model asks for a tool, the code decides whether it may run, the result goes back to the model, and so on until it answers in words. It stops after 6 rounds or 2 minutes.

| Tool | What it does |
|---|---|
| `find_procedure` | What a certificate needs, its fee and its time limit, from the rule card |
| `read_document` | The fields of one document |
| `check_application` | Runs the same rule check as the button, or returns the last result |
| `propose_filed` | Shows the operator a card with the filing date. Nothing is recorded until they approve it |
| `track_deadline` | When a filed application is due |

- No tool approves anything, and none can open another application. Each tool runs only in the states where it makes sense, with arguments that fit its schema.
- The model is told what the documents are, never what they say. That comes only from a tool, as data.
- When an answer follows a check, the screen shows the verdict from the rules beside the model's words.

## The certificate chat

"Ask about certificates" on the first page answers questions about Delhi certificates in English, Hindi or Hinglish, with links to the official pages (`agent/official.py`).

1. **Notes.** `data/official.yaml` holds 74 notes from 29 pages of [e-District Delhi](https://edistrict.delhigovt.nic.in/), the [Revenue Department](https://revenue.delhi.gov.in/) and the [North West district](https://dmnorthwest.delhi.gov.in/). The sites don't allow copying without permission, so the notes give the facts in our own words, with the link and the day the page was read. The chat doesn't open the sites while it answers, so a change there shows up only after the notes are updated.
2. **Search.** Two searches run over the notes: one by words (BM25, after `data/words.yaml` adds the English for Hindi and Hinglish words) and one by meaning (`multilingual-e5-small`, which runs inside the app). Their rankings are merged and the best 5 notes are kept. When two pages disagree, such as 14 or 21 days for an income certificate, both notes are kept so that the answer can say so. Due dates in the app use e-District's 21 days.
3. **Answer.** One call to the model with those notes. It must return the answer, the numbers of the notes it used and whether the notes answer the question at all.
4. **Checks.** Links come from the notes, never from the model. Without a valid note the chat says that it couldn't find the answer. If an answer has a number that isn't in the notes, or the model fails, the chat shows the closest notes instead.

On 57 questions that the notes can answer, the search found the right note 55 times (`python -m evals.questions`, no model calls). The same person wrote the notes and the questions, so real questions will do worse. `python -m evals.questions v1` also scores the answers, with one call for each of the 66 questions. That has not been run yet.

To update a note, open its link, correct the text in `data/official.yaml`, set `read_on` and run `python -m evals.questions`. e-District answers only connections from India.

## The Google Sheets register

- The operator connects once. ArziCheck may use only the sheet it made (`drive.file`), and Google's permission is stored encrypted.
- Each approved application is one row: ID, applicant, certificate, status, approval date, filing date, due date, note. Recording the filing date updates that row.
- A failed write is tried 5 times with growing pauses. If it still fails, the application stays marked as waiting and the operator can try again. ArziCheck looks for the ID in the sheet before it adds a row, so nothing is added twice.
- Applications approved before connecting are added when the operator connects.

## Who can do what

| | Demo | Operator | Admin |
|---|---|---|---|
| Signs in with | nothing | Google, if on the list | Google, if on the list |
| Open and check specimens | yes | yes | yes |
| Add own documents | no | yes | yes |
| Ask the assistant or the certificate chat | 10 questions a day, shared by all visitors | 20 an hour | 20 an hour |
| Keep a register in Google Sheets | no | yes | yes |
| See speed, cost and errors of model calls | no | no | yes |

Everyone sees only their own applications, and each demo visitor gets a workspace of their own. `./run.sh` adds "Use on this computer", an admin sign-in without an account. With it the server accepts connections from that computer only.

## What is logged

- Every call to the model: time, tokens, cost at the provider's list price, and the error if there was one (`llm_calls` table, shown on the Usage page). Never the document text or the reply.
- Every tool the assistant asked for: its name, whether it ran and how long it took (`tool_calls` table). Never its arguments or its result.
- Every API request: a reference (`req_...`), the path, the status and the time. The screen shows the same reference with an error.
- Aadhaar numbers, mobile numbers, PANs and email addresses are hidden in the agent's log, whatever a library prints.

## Photos and privacy

- A photo is opened in memory, its printed text is read by [RapidOCR](https://github.com/RapidAI/RapidOCR) inside the app, and the photo is dropped. ArziCheck keeps no copy and never sends it to the LLM. (The web framework may hold a large upload in a temporary file for the seconds it takes to read.)
- Each page of a PDF is turned into a picture (with [PDFium](https://github.com/pypdfium2-team/pypdfium2)) and read like a photo, so hidden text in a PDF has no effect. A page counts as one paper, so one PDF can hold all of a customer's papers, 12 in one application. Pages in a row with the same kind of paper count as one when nothing on them disagrees. Empty pages are left out.
- A downloaded Aadhaar is locked with the first 4 letters of the name and the year of birth. ArziCheck opens it with the applicant's own details. Any other locked PDF is refused.
- A sideways or upside-down photo is turned upright first, so that a long number stays in one row.
- The front and the back of an Aadhaar card can be two photos. They count as one paper when both show the same last 4 digits and nothing on them disagrees. If only one side is there, the checklist asks for the other one.
- Numbers are masked before the text is saved or sent, the enrolment number on an Aadhaar letter included. In a photo, a row that is only a long number is masked even when parts of it were misread. If a photo looks like an Aadhaar card and no number was found to mask, the whole document is held back.
- Text the reader is unsure of becomes `[unreadable]`. If that is most of the page, the operator is asked for a better photo and nothing is sent.
- Unread details give NEEDS_HUMAN, never READY.

The practice photos are computer-made. How well this reads real phone photos of printed pages has not been measured yet.

Photos are read one at a time, because four phone photos at once need more than the 2 GB that the online server has.

## Consent and deletion

- A new application starts with a notice in Hindi, which the operator reads to the customer: what is kept, what goes to the AI service, and when it is deleted. The time the customer agreed is saved with the application, and the agent refuses papers without it. Specimens take no other papers.
- An application is deleted 7 days after its last change or, once it is filed, 7 days after the certificate is due. The page shows the day. The app looks for old applications every hour, and online a nightly job wakes it for that.
- **Delete now** removes it at once, for example when the customer changes their mind.
- Deleting removes the name, date of birth, PIN codes, everything read from the papers, the result and the questions to the assistant. What stays is the row in the operator's own Google Sheet, and the log of model and tool calls, which holds nothing personal.

`web/privacy.html` tells visitors all this. When you change what is stored, who gets it or for how long, change that page, the foot of `web/index.html` and the notice in `web/src/New.tsx` too.

This follows the ideas of India's Digital Personal Data Protection Act, 2023. It is a design choice, not legal advice.

## Issue codes

| Code | Meaning |
|---|---|
| DOC_MISSING | A required category has no document |
| WRONG_DOC_TYPE | Document not accepted, for example an unregistered rent agreement |
| NAME_MISMATCH | Name differs from the form, or income proof has a near miss of a family member's name |
| FAMILY_NOT_CONFIRMED | Income proof is in a name that no ID proof or declaration gives as parent or spouse |
| DOB_MISMATCH | Date of birth differs from the form |
| ADDRESS_MISMATCH | An address proof or the self-declaration shows a PIN code that isn't on the form |
| OUTSIDE_DELHI | No address proof has a Delhi PIN code |
| RESIDENCE_UNDER_3_YEARS | Domicile: oldest residence proof is less than 3 years old |
| EDUCATION_ONLY_RESIDENCE | Domicile: only education certificates as residence proof |
| EXPIRED | Document is past its validity date |
| SELF_DECLARATION_INCOMPLETE | Unsigned, or declared income is more than 5% away from the family's salary slips |
| ATTESTATION_MISSING | Copies not attested the way the operator's office requires |
| SIDE_MISSING | An Aadhaar photo shows only the front or only the back of the card |
| UNREADABLE | A field needed for a check couldn't be read |

## Not checked yet

Full addresses (only PIN codes are compared), whether a signature is missing from a photo (handwriting isn't read, so a person is asked to look), photo size and background, applications for minors, gaps between residence proofs, and deadlines under the Delhi Time Bound Services Act.

## Sessions and API

A session moves only along these states, and the agent refuses anything else:

`AWAITING_DOCS` → `CHECKING` → `RESULT_READY` → `AWAITING_APPROVAL` → `RESULT_READY` → `SUBMITTED` once the filing date is recorded, with `FAILED` when a check stops and can be retried.

| Call | What it does |
|---|---|
| `GET /api/auth/me`, `POST /api/auth/demo`, `POST /api/auth/logout` | Who is signed in, demo sign-in, sign out |
| `GET /api/auth/google` | Google sign-in, which returns to `/api/auth/google/callback` |
| `GET /api/samples`, `POST /api/samples/{id}` | The specimens, and a new session from one |
| `GET /api/applications` | This user's applications, newest first |
| `POST /api/applications` | Starts a session: `{serviceHint, applicant: {name, dob, pin, permanentPin?}, consent: true}` |
| `GET /api/applications/{sessionId}` | The session: state, documents, progress, result, approvals, the day it is deleted |
| `DELETE /api/applications/{sessionId}` | Deletes it now |
| `POST /api/applications/{sessionId}/documents` | Adds files (multipart `files`): PDF, JPG, PNG or `.txt`. The answer comes once they are read |
| `DELETE /api/applications/{sessionId}/documents/{documentId}` | Removes one |
| `POST /api/applications/{sessionId}/check` | Starts a check and returns at once; the screen asks for the session every 2 seconds |
| `POST /api/applications/{sessionId}/approvals/{approvalId}` | `{decision: "approve" or "reject", note}` |
| `POST /api/applications/{sessionId}/filed` | `{filedOn}`: the day it was filed on the portal. Sets the due date |
| `POST /api/applications/{sessionId}/messages` | `{text}`: a question to the assistant. Returns at once; the answer appears in the session |
| `POST /api/ask` | `{text, earlier?}`: a question about certificates. Returns `{text, sources}`; nothing of it is saved |
| `GET /api/auth/sheet` | Asks Google for permission to make a sheet, then returns to the list |
| `GET /api/sheet`, `POST /api/sheet/sync`, `DELETE /api/sheet` | The connected sheet, write what is waiting, disconnect |
| `GET /api/usage` | Admin only: speed, cost and errors of model calls |
| `GET /health` | Says whether both servers are up |

## Not built yet

- HEIC photos, Hindi-only documents and handwriting. A document like that is reported as not readable.
- Domicile screens.
- Noticing by itself that an official page has changed. The notes are updated by hand.
- Deficiency memos and grievances after filing.
- Confidence scores per field, and correcting a misread field on screen.
