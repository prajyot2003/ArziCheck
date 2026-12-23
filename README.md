# ArziCheck

ArziCheck checks a Delhi Income or Domicile Certificate application before a cyber café or CSC operator files it on [e-District](https://edistrict.delhigovt.nic.in/), so it doesn't come back with a deficiency memo.

## How it works

1. **Read.** Each document's text goes to an LLM, which returns typed fields (document type, name, date of birth, PIN code, dates, income, signature, attestation). The reply must fit a JSON schema and is validated with Pydantic. See `agent/extract.py`.
2. **Check.** Plain Python rules compare those fields with the rule card for the service. The LLM never decides the verdict. See `agent/rules.py` and `data/rules/`.
3. **Report.** A verdict and a list of problems, each with its requirement and the document it came from.

| Verdict | Meaning |
|---|---|
| READY | No problems found |
| FIX_NEEDED | At least one problem the citizen can fix |
| BLOCKED | Can't apply in Delhi (address outside Delhi) |
| NEEDS_HUMAN | Something needed for a check couldn't be read |

## Quick start

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env                       # add your API key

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
| `data/rules/` | Rule cards written from the official Delhi pages |
| `data/operator_settings.yaml` | What the operator's SDM office accepts |
| `data/bundles/` | Specimen applications with fictional names |
| `evals/cases.json` | Expected verdict and issues for each bundle |
| `evals/run.py` | Scores the checker; results go to `evals/results/` |
| `tests/` | Rule tests and the privacy scan |
| `discovery/` | Session notes and the draft problem statement |
| `docs/plan.md` | The 3-week build plan: discovery, scope, architecture, agent design, evals and day-by-day schedule |

More on the data, privacy rules and adding cases in [data/README.md](data/README.md).

## Issue codes

| Code | Meaning |
|---|---|
| DOC_MISSING | A required category has no document |
| WRONG_DOC_TYPE | Document not accepted, for example an unregistered rent agreement |
| NAME_MISMATCH | Name differs from the form |
| DOB_MISMATCH | Date of birth differs from the form |
| OUTSIDE_DELHI | No address proof has a Delhi PIN code |
| RESIDENCE_UNDER_3_YEARS | Domicile: oldest residence proof is less than 3 years old |
| EDUCATION_ONLY_RESIDENCE | Domicile: only education certificates as residence proof |
| EXPIRED | Document is past its validity date |
| SELF_DECLARATION_INCOMPLETE | Unsigned, or declared income is below the salary slips |
| ATTESTATION_MISSING | Copies not attested the way the operator's office requires |
| UNREADABLE | A field needed for a check couldn't be read |

## Not checked yet

Photo size and background, applications for minors, address differences between proofs, gaps between residence proofs, and deadlines under the Delhi Time Bound Services Act.
