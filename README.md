# ArziCheck

[![CI](https://github.com/prajyot2003/ArziCheck/actions/workflows/ci.yml/badge.svg)](https://github.com/prajyot2003/ArziCheck/actions/workflows/ci.yml)

ArziCheck checks a Delhi Income or Domicile Certificate application before a cyber café or CSC operator files it on [e-District](https://edistrict.delhigovt.nic.in/), so it doesn't come back with a deficiency memo.

**Status:** the income certificate works end to end with specimen photos and text, on your own computer or [online](docs/deploy.md). Domicile has rules and test cases but no screens yet. See [Not built yet](#not-built-yet).

## How it works

1. **Read.** The app itself reads the text in a photo (`agent/photo.py`). Aadhaar and other long numbers are masked, then only the text goes to an LLM, which returns typed fields (document type, name, date of birth, PIN code, dates, income, signature, attestation). The reply must fit a JSON schema and is validated with Pydantic. Any name, PIN code, amount or year that isn't in the text is dropped. See `agent/extract.py`.
2. **Check.** Plain Python rules compare those fields with the rule card for the service. The LLM never decides the verdict. See `agent/rules.py` and `data/rules/`.
3. **Report.** A verdict and a checklist. Each problem names its requirement, the document it came from and what to do about it.
4. **Approve.** A person approves the checklist before the application counts as ready to file. Approval stays closed while a problem is open, and needs a note when something couldn't be read. ArziCheck never files anything itself.

```
React (web/src)  ->  Express (web/server.js)  ->  Python agent (agent/service.py)  ->  LLM
  screens              sign-in, limits, /api         photo text, masking, rules        reads masked text only
                                                                |
                                                                v
                                                     SQLite here, Postgres online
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
```

## Layout

| Path | What it holds |
|---|---|
| `agent/extract.py` | One LLM call per document, schema-validated fields |
| `agent/photo.py` | Reads the text in a photo on this computer, or says it can't |
| `agent/rules.py` | Rule checks, issue codes and the verdict |
| `agent/check.py` | Reads a bundle, runs both steps, prints the problems |
| `agent/service.py` | The agent's API: sessions, background check, approval |
| `agent/store.py` | Saves sessions and the log of model calls: SQLite (`var/app.db`), or Postgres when `DATABASE_URL` is set |
| `agent/logs.py` | Hides personal numbers in the server log |
| `web/server.js` | Express gateway: serves the screens, checks who may do what and passes `/api` calls to the agent |
| `web/auth.js` | Sign-in with Google, the demo, or this computer |
| `web/src/` | React screens |
| `run.sh` | Starts the app on this computer |
| `Dockerfile`, `start.sh` | The container with both servers |
| `deploy.sh` | Puts the container on Google Cloud Run |
| `.github/workflows/ci.yml` | Runs every test and starts the container on each push |
| `data/rules/` | Rule cards written from the official Delhi pages |
| `data/fixes.yaml` | What to do about each issue code |
| `data/operator_settings.yaml` | What the operator's SDM office accepts |
| `data/bundles/` | Specimen applications with fictional names |
| `data/samples.yaml` | The specimens anyone can open from the start page |
| `data/photos/` | Practice photos of some specimens, and one blurred one |
| `tools/make_photos.py` | Makes practice photos from a bundle |
| `evals/cases.json` | Expected verdict and issues for each bundle |
| `evals/run.py` | Scores the checker; results go to `evals/results/` |
| `tests/`, `web/server.test.js` | Rules, labelled income cases, API, sign-in and privacy scan. None of them call the LLM |
| `docs/deploy.md` | Going online: what to set up, release, roll back, change keys |
| `docs/plan.md` | The 3-week build plan: discovery, scope, architecture, agent design, evals and day-by-day schedule |

More on the data, privacy rules and adding cases in [data/README.md](data/README.md).

## Who can do what

| | Demo | Operator | Admin |
|---|---|---|---|
| Signs in with | nothing | Google, if on the list | Google, if on the list |
| Open and check specimens | yes | yes | yes |
| Add own documents | no | yes | yes |
| See speed, cost and errors of model calls | no | no | yes |

Everyone sees only their own applications, and each demo visitor gets a workspace of their own. `./run.sh` adds "Use on this computer", an admin sign-in without an account. With it the server accepts connections from that computer only.

## What is logged

- Every call to the model: time, tokens, cost at the provider's list price, and the error if there was one (`llm_calls` table, shown on the Usage page). Never the document text or the reply.
- Every API request: a reference (`req_...`), the path, the status and the time. The screen shows the same reference with an error.
- Aadhaar numbers, mobile numbers, PANs and email addresses are hidden in the agent's log, whatever a library prints.

## Photos and privacy

- A photo is opened in memory, its printed text is read by [RapidOCR](https://github.com/RapidAI/RapidOCR) inside the app, and the photo is dropped. ArziCheck keeps no copy and never sends it to the LLM. (The web framework may hold a large upload in a temporary file for the seconds it takes to read.)
- Numbers are masked before the text is saved or sent. If a photo looks like an Aadhaar card and no number was found to mask, the whole document is held back.
- Text the reader is unsure of becomes `[unreadable]`. If that is most of the page, the operator is asked for a better photo and nothing is sent.
- Unread details give NEEDS_HUMAN, never READY.

The practice photos are computer-made. How well this reads real phone photos of printed pages has not been measured yet.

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
| UNREADABLE | A field needed for a check couldn't be read |

## Not checked yet

Full addresses (only PIN codes are compared), whether a signature is missing from a photo (handwriting isn't read, so a person is asked to look), photo size and background, applications for minors, gaps between residence proofs, and deadlines under the Delhi Time Bound Services Act.

## Sessions and API

A session moves only along these states, and the agent refuses anything else:

`AWAITING_DOCS` → `CHECKING` → `RESULT_READY` → `AWAITING_APPROVAL` → `RESULT_READY`, with `FAILED` when a check stops and can be retried.

| Call | What it does |
|---|---|
| `GET /api/auth/me`, `POST /api/auth/demo`, `POST /api/auth/logout` | Who is signed in, demo sign-in, sign out |
| `GET /api/auth/google` | Google sign-in, which returns to `/api/auth/google/callback` |
| `GET /api/samples`, `POST /api/samples/{id}` | The specimens, and a new session from one |
| `GET /api/applications` | This user's applications, newest first |
| `POST /api/applications` | Starts a session: `{serviceHint, applicant: {name, dob, pin, permanentPin?}}` |
| `GET /api/applications/{sessionId}` | The session: state, documents, progress, result, approvals |
| `POST /api/applications/{sessionId}/documents` | Adds files (multipart `files`): JPG, PNG or `.txt`. The answer comes once the photos are read |
| `DELETE /api/applications/{sessionId}/documents/{documentId}` | Removes one |
| `POST /api/applications/{sessionId}/check` | Starts a check and returns at once; the screen asks for the session every 2 seconds |
| `POST /api/applications/{sessionId}/approvals/{approvalId}` | `{decision: "approve" or "reject", note}` |
| `GET /api/register` | Applications approved as ready to file |
| `GET /api/usage` | Admin only: speed, cost and errors of model calls |
| `GET /health` | Says whether both servers are up |

## Not built yet

- PDFs, HEIC photos, Hindi-only documents and handwriting. A document like that is reported as not readable.
- Domicile screens, chat, and answers from the official pages.
- The Google Sheets register, and the tool-calling agent loop.
- A consent step and automatic deletion of old applications. Until then only specimens should be used.
- Confidence scores per field, and correcting a misread field on screen.
