"""Stands in for the model in tests: reads the fixed layout of the income specimens with plain patterns.

It never misreads, so a wrong verdict in a test is a fault in the rules or the app, not in the reading.
"""
import re

from agent.extract import DocFields, blank_signature_line

TITLES = {"आधार": "aadhaar", "DRIVING LICENCE": "driving_licence", "ELECTRICITY BILL": "electricity_bill",
          "RENT AGREEMENT": "rent_agreement", "Pay Slip": "salary_slip", "FEE RECEIPT": "school_fee_receipt",
          "SELF DECLARATION": "self_declaration"}


def find(pattern, text):
    m = re.search(pattern, text, re.IGNORECASE | re.MULTILINE)
    return m and m.group(1).strip()


def amount(value):
    return int(value.replace(",", "")) if value else None


def iso(value):
    return value and "-".join(reversed(re.split(r"[/-]", value)))


def read_specimen(text):
    kind = next((k for title, k in TITLES.items() if title in text), "aadhaar" if "XXXX XXXX" in text else "other")
    declaration = kind == "self_declaration"
    name = find(r"Name\s*:\s*(.+?)(?:\s{2,}|$)", text) or find(r"^I, ([^,]+),", text) or find(r"^([A-Z][a-z]+ [A-Z][a-z]+)$", text) \
        or find(r"Parent: (.+)", text) or find(r"M[sr]\. ([\w ]+) \(Tenant\)", text)
    return DocFields(
        doc_type=kind, name=name, guardian_name=find(r"[DSW]/O (?:Shri )?([A-Z][a-z]+(?: [A-Z][a-z]+)+)", text), dob=iso(find(r"(?:DOB|Date of Birth)\s*:\s*([\d/-]+)", text)),
        pin_code=None if kind in ("salary_slip", "school_fee_receipt") else find(r"- ([1-9]\d{5})\b", text),
        doc_date=None, valid_until=iso(find(r"Valid Till[^:]*:\s*([\d/-]+)", text)),
        registered="NOTARY" not in text if kind == "rent_agreement" else None,
        monthly_income=amount(find(r"Gross Earnings\s+([\d,]+)", text)) if kind == "salary_slip" else None,
        declared_annual_income=amount(find(r"annual income .*?Rs\. ([\d,]+)", text)) if declaration else None,
        signed=not blank_signature_line(text) if declaration else None,
        attestation="self" if "Self attested" in text else "none",
    )
