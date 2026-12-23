# ArziCheck

ArziCheck checks a Delhi Income or Domicile Certificate application before a cyber café or CSC operator files it on [e-District](https://edistrict.delhigovt.nic.in/), so it doesn't come back with a deficiency memo.

**Status:** the income certificate works end to end on this computer, with text specimens. Domicile has rules and test cases but no screens yet. See [Not built yet](#not-built-yet).

## How it works

1. **Read.** Aadhaar numbers are masked, then each document's text goes to an LLM, which returns typed fields (document type, name, date of birth, PIN code, dates, income, signature, attestation). The reply must fit a JSON schema and is validated with Pydantic. See `agent/extract.py`.
2. **Check.** Plain Python rules compare those fields with the rule card for the service. The LLM never decides the verdict. See `agent/rules.py` and `data/rules/`.
3. **Report.** A verdict and a checklist. Each problem names its requirement, the document it came from and what to do about it.
4. **Approve.** A person approves the checklist before the application counts as ready to file. Approval stays closed while a problem is open, and needs a note when something couldn't be read. ArziCheck never files anything itself.

```
React (web/src)  ->  Express (web/server.js)  ->  Python agent (agent/service.py)  ->  LLM
  screens              /api, adds the token          sessions, rules, approvals        reads one document at a time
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

To try it, start an application with the name, date of birth and PIN code from `data/bundles/b004/form.json`, then upload that folder's `.txt` files. The check uses one LLM request per document.

The checker also runs without the app:

```bash
source .venv/bin/activate
python -m pytest                           # rule checks and privacy scan, no API key needed
python -m agent.check data/bundles/b002    # check one application
python -m evals.run v0                     # score every case, saves evals/results/v0.json
```

## Layout

| Path | What it holds |
|---|---|
| `agent/extract.py` | One LLM call per document, schema-validated fields |
| `agent/rules.py` | Rule checks, issue codes and the verdict |
| `agent/check.py` | Reads a bundle, runs both steps, prints the problems |
| `agent/service.py` | The agent's API: sessions, background check, approval |
| `agent/store.py` | Saves sessions in SQLite (`var/arzicheck.db`) |
| `web/server.js` | Express gateway: serves the screens and passes `/api` calls to the agent |
| `web/src/` | React screens |
| `run.sh` | Starts the agent and the web server together |
| `data/rules/` | Rule cards written from the official Delhi pages |
| `data/fixes.yaml` | What to do about each issue code |
| `data/operator_settings.yaml` | What the operator's SDM office accepts |
| `data/bundles/` | Specimen applications with fictional names |
| `evals/cases.json` | Expected verdict and issues for each bundle |
| `evals/run.py` | Scores the checker; results go to `evals/results/` |
| `tests/` | Rules, labelled income cases, API and privacy scan. None of them call the LLM |
| `docs/plan.md` | The 3-week build plan: discovery, scope, architecture, agent design, evals and day-by-day schedule |

More on the data, privacy rules and adding cases in [data/README.md](data/README.md).

## Issue codes

| Code | Meaning |
|---|---|
| DOC_MISSING | A required category has no document |
| WRONG_DOC_TYPE | Document not accepted, for example an unregistered rent agreement |
| NAME_MISMATCH | Name differs from the form |
| DOB_MISMATCH | Date of birth differs from the form |
| ADDRESS_MISMATCH | An address proof or the self-declaration shows a PIN code that isn't on the form |
| OUTSIDE_DELHI | No address proof has a Delhi PIN code |
| RESIDENCE_UNDER_3_YEARS | Domicile: oldest residence proof is less than 3 years old |
| EDUCATION_ONLY_RESIDENCE | Domicile: only education certificates as residence proof |
| EXPIRED | Document is past its validity date |
| SELF_DECLARATION_INCOMPLETE | Unsigned, or declared income is more than 5% away from the salary slip |
| ATTESTATION_MISSING | Copies not attested the way the operator's office requires |
| UNREADABLE | A field needed for a check couldn't be read |

## Not checked yet

Full addresses (only PIN codes are compared), income from more than one earner (a parent's salary slip is flagged as a name mismatch), photo size and background, applications for minors, gaps between residence proofs, and deadlines under the Delhi Time Bound Services Act.

## Sessions and API

A session moves only along these states, and the agent refuses anything else:

`AWAITING_DOCS` → `CHECKING` → `RESULT_READY` → `AWAITING_APPROVAL` → `RESULT_READY`, with `FAILED` when a check stops and can be retried.

| Call | What it does |
|---|---|
| `POST /api/applications` | Starts a session: `{serviceHint, applicant: {name, dob, pin, permanentPin?}}` |
| `GET /api/applications/{sessionId}` | The session: state, documents, progress, result, approvals |
| `POST /api/applications/{sessionId}/documents` | Adds files (multipart `files`) |
| `DELETE /api/applications/{sessionId}/documents/{documentId}` | Removes one |
| `POST /api/applications/{sessionId}/check` | Starts a check and returns at once; the screen asks for the session every 2 seconds |
| `POST /api/applications/{sessionId}/approvals/{approvalId}` | `{decision: "approve" or "reject", note}` |
| `GET /api/register` | Applications approved as ready to file |

## Not built yet

- Photos and PDFs. Only `.txt` specimens are read. Masking the Aadhaar number inside an image comes first.
- Domicile screens, chat, and answers from the official pages.
- Login, deployment, Postgres and the Google Sheets register. Until then the app accepts connections from this computer only, and only specimens should be used.
- Confidence scores per field, and correcting a misread field on screen.
