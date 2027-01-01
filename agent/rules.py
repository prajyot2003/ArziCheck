"""Rule checks: plain Python, no LLM. Turns extracted document fields into issues and a verdict.

A document here is a dict of fields (see agent/extract.py) plus "file".
Dates are ISO strings (YYYY-MM-DD), which sort correctly as plain strings.
"""
import re
from difflib import SequenceMatcher
from pathlib import Path

import yaml

DATA = Path(__file__).resolve().parent.parent / "data"
FIXES = yaml.safe_load((DATA / "fixes.yaml").read_text(encoding="utf-8"))  # issue code -> what to do about it

SEVERITY = {
    "DOC_MISSING": "block",
    "WRONG_DOC_TYPE": "block",
    "NAME_MISMATCH": "block",
    "DOB_MISMATCH": "block",
    "ADDRESS_MISMATCH": "block",
    "OUTSIDE_DELHI": "block",
    "RESIDENCE_UNDER_3_YEARS": "block",
    "EDUCATION_ONLY_RESIDENCE": "block",
    "EXPIRED": "block",
    "SELF_DECLARATION_INCOMPLETE": "block",
    "ATTESTATION_MISSING": "block",
    "FAMILY_NOT_CONFIRMED": "needs_human",
    "SIDE_MISSING": "needs_human",
    "UNREADABLE": "needs_human",
}


def load_card(service):
    return yaml.safe_load((DATA / "rules" / f"{service}.yaml").read_text(encoding="utf-8"))


def issue(code, requirement, message):
    return {"code": code, "severity": SEVERITY[code], "requirement": requirement, "message": message,
            "fix": FIXES[code]}


def norm_name(name):
    # "POOJA  Kumari." -> "pooja kumari"
    # ponytail: exact match after this; spelling variants (Pooja/Puja) are flagged. Agree a name policy with the operator.
    return " ".join(re.sub(r"[^a-z]", " ", name.lower()).split())


def rupees(n):
    # 264000 -> "Rs 2,64,000"
    return "Rs " + re.sub(r"(\d)(?=(\d\d)+\d$)", r"\1,", str(n))


# --- an Aadhaar card photographed one side at a time: the name and date of birth are on the front, the address on the back ---

def agree(a, b):
    """Two parts of what may be one paper don't contradict each other."""
    return (all(not a[k] or not b[k] or a[k] == b[k] for k in ("dob", "pin_code", "monthly_income", "declared_annual_income"))
            and (not a["name"] or not b["name"] or norm_name(a["name"]) == norm_name(b["name"])))


def same_card(a, b):
    """Two Aadhaar papers that show the same number."""
    return a["doc_type"] == b["doc_type"] == "aadhaar" and bool({*a.get("number_ends", ())} & {*b.get("number_ends", ())}) and agree(a, b)


def next_page(a, b):
    """Two pages in a row in one PDF with the same kind of paper, such as a rent agreement. An Aadhaar card has its number to go by."""
    return bool(a.get("pdf")) and a["pdf"] == b.get("pdf") and a["doc_type"] == b["doc_type"] != "aadhaar" and agree(a, b)


def join_sides(docs):
    """Make one paper of the two sides of a card, or of its pages, so that neither is asked for what is printed on the other."""
    out = []
    for d in docs:
        n = next((n for n, other in enumerate(out) if same_card(other, d) or other is out[-1] and next_page(other, d)), None)
        if n is None:
            out.append(d)
            continue
        a = out[n]
        out[n] = {k: a[k] or d[k] for k in a} | {
            "file": f"{a['file']} + {d['file'].removeprefix(a['pdf'] + ' ') if a.get('pdf') else d['file']}",
            "number_ends": [*a["number_ends"], *d["number_ends"]],
            "doc_date": min(filter(None, (a["doc_date"], d["doc_date"])), default=None),
            # A copy counts as attested only if both sides of it do.
            "attestation": "none" if "none" in (a["attestation"], d["attestation"]) else a["attestation"] or d["attestation"]}
    return out


def one_side(d):
    """'front' or 'back' if that is all an Aadhaar photo seems to show. Two joined sides have " + " in the name, which an upload can't have."""
    if d["doc_type"] != "aadhaar" or not d.get("photo") or " + " in d["file"]:
        return None
    if d["pin_code"]:
        return None if d["name"] or d["dob"] else "back"
    return "front" if d["name"] else None


def other_side(req, d):
    """Ask for the side that is missing, because a clearer copy of this one would not help."""
    return issue("SIDE_MISSING", req, f"{d['file']}: no PIN code seen. On an Aadhaar card the address is on the back" if one_side(d) == "front"
                 else f"{d['file']}: no name seen. On an Aadhaar card it is on the front")


# --- checks: each takes (requirement id, matching documents, context) and returns a list of issues ---

def name_matches_applicant(req, docs, ctx):
    want = ctx["form"]["name"]
    out = []
    for d in docs:
        if one_side(d) == "back":
            out.append(other_side(req, d))
        elif not d["name"]:
            out.append(issue("UNREADABLE", req, f"{d['file']}: name not readable"))
        elif norm_name(d["name"]) != norm_name(want):
            out.append(issue("NAME_MISMATCH", req, f"{d['file']}: '{d['name']}' does not match form name '{want}'"))
    return out


def income_is_of_family(req, docs, ctx):
    """Income proof may be in the name of the applicant, or of the parent or spouse on the ID proof or declaration."""
    # ponytail: 0.8 separates Pooja/Puja Sharma (a misspelling) from Sunita/Puja Sharma (two people). Tune it with the name policy.
    papers = ("aadhaar", "pan", "voter_id", "passport", "driving_licence", "self_declaration")
    family = {norm_name(ctx["form"]["name"])}
    family |= {norm_name(d["guardian_name"]) for d in ctx["all_docs"] if d["doc_type"] in papers and d["guardian_name"]}
    out = []
    for d in docs:
        name = norm_name(d["name"] or "")
        close = [f for f in family if SequenceMatcher(None, name, f).ratio() >= 0.8]
        if not name:
            out.append(issue("UNREADABLE", req, f"{d['file']}: name not readable"))
        elif name not in family and close:
            out.append(issue("NAME_MISMATCH", req, f"{d['file']}: '{d['name']}' is spelled '{close[0].title()}' on the other papers"))
        elif name not in family:
            out.append(issue("FAMILY_NOT_CONFIRMED", req, f"{d['file']}: '{d['name']}' is not named as family on the other papers"))
    return out


def pin_in_delhi(req, docs, ctx):
    pins = [d["pin_code"] for d in docs if d["pin_code"]]
    if not pins:
        return [other_side(req, d) for d in docs if one_side(d)] or [issue("UNREADABLE", req, "no PIN code readable on any address proof")]
    if not any(p.startswith("110") for p in pins):  # every Delhi PIN code starts with 110
        return [issue("OUTSIDE_DELHI", req, f"PIN code {', '.join(pins)} is not in Delhi")]
    return []


def form_address_proved(req, docs, ctx):
    """At least one proof shows the PIN code the form gives for this address."""
    want = ctx["form_pins"][req]
    pins = [d["pin_code"] for d in docs if d["pin_code"]]
    if pins and want not in pins:  # no readable PIN at all is reported by pin_in_delhi
        return [issue("ADDRESS_MISMATCH", req, f"no document shows PIN code {want} from the form")]
    return []


def addresses_match_form(req, docs, ctx):
    """Every document shows a PIN code, and it is one from the form."""
    # ponytail: compares PIN codes, not full addresses, so two addresses under one PIN pass. Add an address field if
    # operators see returns for those.
    allowed = set(ctx["form_pins"].values())
    return [issue("ADDRESS_MISMATCH", req, f"{d['file']}: PIN code {d['pin_code']} is not on the form ({', '.join(sorted(allowed))})")
            if d["pin_code"] else other_side(req, d) if one_side(d) else issue("UNREADABLE", req, f"{d['file']}: PIN code not readable")
            for d in docs if d["pin_code"] not in allowed]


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
    # Handwriting in a photo is not read, so a photo can show that a signature is there but not that it is missing.
    return [issue("UNREADABLE", req, f"{d['file']}: no signature could be read in the photo, look for it on the paper") if d.get("photo")
            else issue("SELF_DECLARATION_INCOMPLETE", req, f"{d['file']}: not signed") for d in docs if not d["signed"]]


def income_matches_salary_slips(req, docs, ctx):
    """The declared family income is within 5% of 12 months of the family's salary slips."""
    proofs = [d for d in ctx["all_docs"] if d["doc_type"] in ("salary_slip", "other_income_document")]
    # Only salary slip amounts are extracted, so any other income document is always left to the operator.
    unread = [d for d in proofs if not d["monthly_income"]] + [d for d in docs if d["declared_annual_income"] is None]
    out = [issue("UNREADABLE", req, f"{d['file']}: income amount not read, compare it by hand") for d in unread]
    earners = {}  # one amount per person, so slips for several months are not added together
    for d in proofs:
        if d["monthly_income"]:
            who = norm_name(d["name"] or "")
            earners[who] = max(earners.get(who, 0), d["monthly_income"])
    if not earners:
        return out
    # ponytail: 5% is the plan's figure. Ask the operator how offices treat small gaps.
    yearly = 12 * sum(earners.values())
    for d in docs:
        declared = d["declared_annual_income"]
        if declared is None:
            continue
        too_high = declared > yearly * 1.05 and not unread  # an unread proof may explain a higher figure
        if declared < yearly * 0.95 or too_high:
            out.append(issue("SELF_DECLARATION_INCOMPLETE", req,
                             f"{d['file']}: declares {rupees(declared)} a year, salary slips show {rupees(yearly)} a year"))
    return out


def dob_matches_applicant(req, docs, ctx):
    want = ctx["form"]["dob"]
    prints_dob = ("aadhaar", "pan", "passport", "driving_licence", "birth_certificate")
    return [issue("DOB_MISMATCH", req, f"{d['file']}: date of birth {d['dob']} does not match form {want}")
            if d["dob"] else issue("UNREADABLE", req, f"{d['file']}: date of birth not readable")
            for d in docs if d["dob"] != want and (d["dob"] or d["doc_type"] in prints_dob) and one_side(d) != "back"]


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
    wanted = {"self": "self-attested", "gazetted": "attested by a Gazetted Officer"}[need]
    return [issue("UNREADABLE", req, f"{d['file']}: could not read in the photo that it is {wanted}, look at the paper") if d.get("photo")
            else issue("ATTESTATION_MISSING", req, f"{d['file']}: not {wanted}")
            for d in docs if d["doc_type"] != "self_declaration" and d["attestation"] not in accepted]


CHECKS = {f.__name__: f for f in [
    name_matches_applicant, income_is_of_family, pin_in_delhi, form_address_proved, addresses_match_form,
    rent_agreement_registered, spans_3_years, not_education_only, signed, income_matches_salary_slips, dob_matches_applicant, not_expired, attested,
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


def describe(d):
    """One line of evidence for a document that passed, such as 'aadhaar.txt: Pooja Kumari, PIN 110085'."""
    facts = [d["name"], d["pin_code"] and f"PIN {d['pin_code']}", d["monthly_income"] and f"{rupees(d['monthly_income'])} a month",
             d["declared_annual_income"] and f"{rupees(d['declared_annual_income'])} a year"]
    return f"{d['file']}: {', '.join(f for f in facts if f) or d['doc_type'].replace('_', ' ')}"


def check_bundle(service, form, as_of, docs, settings, unread=()):
    """form: what the operator typed ({"name", "dob", "pin", "permanent_pin"}; the income certificate needs the PINs).
    docs: extracted fields, with "photo": True for photos and "number_ends" from agent/photo.py. unread: one message per document that could not be read.
    Returns the verdict, the issues, and the requirements that passed with their evidence."""
    docs = join_sides(docs)
    card = load_card(service)
    form_pins = {"present_address_proof": form.get("pin"),
                 "permanent_address_proof": form.get("permanent_pin") or form.get("pin")}
    ctx = {"form": form, "form_pins": form_pins, "as_of": as_of, "settings": settings, "all_docs": docs}
    issues = [issue("UNREADABLE", "all_documents", message) for message in unread]
    passed = []
    for req in card["requirements"]:
        matching = [d for d in docs if d["doc_type"] in req["any_of"]]
        if not matching:
            issues.append(issue("DOC_MISSING", req["id"], f"needs one of: {', '.join(req['any_of']).replace('_', ' ')}"))
            continue
        found = [i for name in req.get("checks", []) for i in CHECKS[name](req["id"], matching, ctx)]
        issues += [i for n, i in enumerate(found) if i not in found[:n]]  # two checks can ask for the same missing side
        if not found:
            passed.append({"requirement": req["id"], "message": "; ".join(map(describe, matching))})
    found = [i for name in card["checks_all_documents"] for i in CHECKS[name]("all_documents", docs, ctx)]
    issues += found
    if not found and not unread:
        passed.append({"requirement": "all_documents", "message": f"dates of birth, expiry dates and attestation checked on {len(docs)} documents"})
    return {"verdict": verdict(issues), "issues": issues, "passed": passed}
