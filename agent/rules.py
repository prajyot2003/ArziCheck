"""Rule checks: plain Python, no LLM. Turns extracted document fields into issues and a verdict.

A document here is a dict of fields (see agent/extract.py) plus "file".
Dates are ISO strings (YYYY-MM-DD), which sort correctly as plain strings.
"""
import re
from pathlib import Path

import yaml

RULES_DIR = Path(__file__).resolve().parent.parent / "data" / "rules"

SEVERITY = {
    "DOC_MISSING": "block",
    "WRONG_DOC_TYPE": "block",
    "NAME_MISMATCH": "block",
    "DOB_MISMATCH": "block",
    "OUTSIDE_DELHI": "block",
    "RESIDENCE_UNDER_3_YEARS": "block",
    "EDUCATION_ONLY_RESIDENCE": "block",
    "EXPIRED": "block",
    "SELF_DECLARATION_INCOMPLETE": "block",
    "ATTESTATION_MISSING": "block",
    "UNREADABLE": "needs_human",
}


def load_card(service):
    return yaml.safe_load((RULES_DIR / f"{service}.yaml").read_text(encoding="utf-8"))


def issue(code, requirement, message):
    return {"code": code, "severity": SEVERITY[code], "requirement": requirement, "message": message}


def norm_name(name):
    # "POOJA  Kumari." -> "pooja kumari"
    # ponytail: exact match after this; spelling variants (Pooja/Puja) are flagged. Agree a name policy with the operator.
    return " ".join(re.sub(r"[^a-z]", " ", name.lower()).split())


# --- checks: each takes (requirement id, matching documents, context) and returns a list of issues ---

def name_matches_applicant(req, docs, ctx):
    want = ctx["form"]["name"]
    out = []
    for d in docs:
        if not d["name"]:
            out.append(issue("UNREADABLE", req, f"{d['file']}: name not readable"))
        elif norm_name(d["name"]) != norm_name(want):
            out.append(issue("NAME_MISMATCH", req, f"{d['file']}: '{d['name']}' does not match form name '{want}'"))
    return out


def pin_in_delhi(req, docs, ctx):
    pins = [d["pin_code"] for d in docs if d["pin_code"]]
    if not pins:
        return [issue("UNREADABLE", req, "no PIN code readable on any address proof")]
    if not any(p.startswith("110") for p in pins):  # every Delhi PIN code starts with 110
        return [issue("OUTSIDE_DELHI", req, f"PIN code {', '.join(pins)} is not in Delhi")]
    return []


def rent_agreement_registered(req, docs, ctx):
    return [issue("WRONG_DOC_TYPE", req, f"{d['file']}: rent agreement is not registered")
            for d in docs if d["doc_type"] == "rent_agreement" and d["registered"] is False]


def spans_3_years(req, docs, ctx):
    as_of = ctx["as_of"]
    cutoff = f"{int(as_of[:4]) - 3}{as_of[4:]}"
    dates = [d["doc_date"] for d in docs if d["doc_date"]]
    # ponytail: checks only the oldest proof, not gaps between proofs. Add a gap check if SDM offices ask year by year.
    if not dates or min(dates) > cutoff:
        oldest = min(dates) if dates else "none dated"
        return [issue("RESIDENCE_UNDER_3_YEARS", req, f"oldest residence proof is {oldest}; need one from {cutoff} or earlier")]
    return []


def not_education_only(req, docs, ctx):
    if all(d["doc_type"] == "school_certificate" for d in docs):
        return [issue("EDUCATION_ONLY_RESIDENCE", req, "only education certificates given as residence proof")]
    return []


def signed(req, docs, ctx):
    return [issue("SELF_DECLARATION_INCOMPLETE", req, f"{d['file']}: not signed") for d in docs if not d["signed"]]


def income_matches_salary_slips(req, docs, ctx):
    slips = [d["monthly_income"] for d in ctx["all_docs"] if d["doc_type"] == "salary_slip" and d["monthly_income"]]
    if not slips:
        return []
    yearly = 12 * max(slips)
    # ponytail: one earner, no tolerance. Ask the operator how offices treat several slips or small gaps.
    return [issue("SELF_DECLARATION_INCOMPLETE", req,
                  f"{d['file']}: declares Rs {d['declared_annual_income']} a year, salary slip shows Rs {yearly} a year")
            for d in docs if d["declared_annual_income"] is not None and d["declared_annual_income"] < yearly]


def dob_matches_applicant(req, docs, ctx):
    want = ctx["form"]["dob"]
    return [issue("DOB_MISMATCH", req, f"{d['file']}: date of birth {d['dob']} does not match form {want}")
            for d in docs if d["dob"] and d["dob"] != want]


# Bills, receipts, slips, certificates and lifetime IDs have no validity period, so a date the model reads as
# "valid until" on them (a bill's payment due date, say) is never an expiry.
NO_EXPIRY = {"aadhaar", "pan", "voter_id", "electricity_bill", "water_bill", "gas_bill", "telephone_bill",
             "bank_passbook", "house_tax_receipt", "rent_receipt", "salary_slip", "school_fee_receipt",
             "school_certificate", "birth_certificate", "self_declaration"}


def not_expired(req, docs, ctx):
    return [issue("EXPIRED", req, f"{d['file']}: valid until {d['valid_until']}")
            for d in docs if d["doc_type"] not in NO_EXPIRY and d["valid_until"] and d["valid_until"] < ctx["as_of"]]


def attested(req, docs, ctx):
    need = ctx["settings"]["attestation"]
    accepted = {"self": ["self", "gazetted"], "gazetted": ["gazetted"]}[need]
    # The self-declaration is an original, not a copy, so it is not attested.
    return [issue("ATTESTATION_MISSING", req, f"{d['file']}: attestation is '{d['attestation'] or 'none'}', office needs {need}")
            for d in docs if d["doc_type"] != "self_declaration" and d["attestation"] not in accepted]


CHECKS = {f.__name__: f for f in [
    name_matches_applicant, pin_in_delhi, rent_agreement_registered, spans_3_years, not_education_only,
    signed, income_matches_salary_slips, dob_matches_applicant, not_expired, attested,
]}


def verdict(issues):
    codes = {i["code"] for i in issues}
    if "OUTSIDE_DELHI" in codes:
        return "BLOCKED"  # fixing papers won't help; the citizen applies in their own state
    if any(i["severity"] == "needs_human" for i in issues):
        return "NEEDS_HUMAN"
    if any(i["severity"] == "block" for i in issues):
        return "FIX_NEEDED"
    return "READY"


def check_bundle(service, form, as_of, docs, settings):
    """form: what the operator typed ({"name", "dob"}). docs: extracted fields. Returns verdict and issues."""
    card = load_card(service)
    ctx = {"form": form, "as_of": as_of, "settings": settings, "all_docs": docs}
    issues = []
    for req in card["requirements"]:
        matching = [d for d in docs if d["doc_type"] in req["any_of"]]
        if not matching:
            issues.append(issue("DOC_MISSING", req["id"], f"needs one of: {', '.join(req['any_of'])}"))
            continue
        for name in req.get("checks", []):
            issues += CHECKS[name](req["id"], matching, ctx)
    for name in card["checks_all_documents"]:
        issues += CHECKS[name]("all_documents", docs, ctx)
    return {"verdict": verdict(issues), "issues": issues}
