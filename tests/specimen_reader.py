"""Stands in for the model in tests: reads the known layouts of the income specimens with plain patterns.

It never misreads, so a wrong verdict in a test is a fault in the label, the rules or the app, not in the reading.
"""
import re
import unicodedata

from agent.extract import DocFields, blank_signature_line

# First match wins, so a title that can also appear inside another document comes later.
TITLES = {"आधार": "aadhaar", "DRIVING LICENCE": "driving_licence", "ELECTOR PHOTO": "voter_id", "PASSPORT": "passport",
          "Permanent Account Number Card": "pan", "PASS BOOK": "bank_passbook", "INCOME TAX RETURN": "other_income_document",
          "ELECTRICITY BILL": "electricity_bill", "GAS BILL": "gas_bill", "WATER BILL": "water_bill",
          "TELEPHONE BILL": "telephone_bill", "RENT AGREEMENT": "rent_agreement", "RENT RECEIPT": "rent_receipt",
          "Pay Slip": "salary_slip", "SALARY SLIP": "salary_slip", "Payslip": "salary_slip", "FEE RECEIPT": "school_fee_receipt",
          "SELF DECLARATION": "self_declaration", "स्व-घोषणा": "self_declaration"}
HINDI_NAMES = {"सुशीला मौर्य": "Sushila Maurya"}  # the only declaration in Hindi among the income cases


def find(pattern, text):
    m = re.search(pattern, text, re.IGNORECASE | re.MULTILINE)
    return m and m.group(1).strip()


def amount(value):
    return int(value.replace(",", "")) if value else None


def iso(value):
    return value and "-".join(reversed(re.split(r"[/-]", value)))


def read_name(kind, text):
    if kind == "passport":
        return f"{find(r'Given Name\(s\)\n(.+)', text)} {find(r'Surname\n(.+)', text)}"
    hindi = find(r"^मैं, ([^,]+),", text)
    return HINDI_NAMES.get(hindi) if hindi else (
        find(r"M[sr]\. ([\w ]+) \(Tenant\)", text) or find(r"^(?!Father|Husband).*Name[^:\n]*:\s*(.+?)(?:\s{2,}|$)", text)
        or find(r"^I, ([^,]+),", text) or find(r"(?:Parent|Paid by): (.+)", text) or find(r"^([A-Z][a-z]+ [A-Z][a-z]+)$", text))


def read_specimen(text):
    text = "".join(str(unicodedata.digit(c)) if c.isdigit() else c for c in text)  # Hindi digits
    kind = next((k for title, k in TITLES.items() if title in text), "aadhaar" if "XXXX XXXX" in text else "other")
    declaration = kind == "self_declaration"
    # The tenant's address follows "lets out"; the landlord's own address comes before it.
    pin = find(r"(?:- ?|PIN(?: Code)?: )([1-9]\d{2} ?\d{3})\b", text.split("lets out")[-1])
    return DocFields(
        doc_type=kind, name=read_name(kind, text),
        guardian_name=find(r"(?:[DSW]/O|S/D/W of|(?:Father|Husband)'s Name) ?:? ?(?:Shri )?([A-Z][a-z]+(?: [A-Z][a-z]+)+)", text),
        dob=iso(find(r"(?:DOB|Date of Birth)\s*:\s*(\d\d[/-]\d\d[/-]\d{4})", text)),
        pin_code=None if kind in ("salary_slip", "school_fee_receipt") or not pin else pin.replace(" ", ""),
        doc_date=None, valid_until=iso(find(r"(?:Valid Till[^:]*:|Date of Expiry:|tenancy is for .* to)\s*([\d/-]+)", text)),
        registered="NOTARY" not in text if kind == "rent_agreement" else None,
        monthly_income=amount(find(r"(?:Gross Earnings|GROSS SALARY|Total Earnings \(A\))[\s.]+([\d,]+)", text)) if kind == "salary_slip" else None,
        declared_annual_income=amount(find(r"(?:income|आय) .*?(?:Rs\.?|रु\.) ([\d,]+)", text)) if declaration else None,
        signed=not blank_signature_line(text) if declaration else None,
        attestation="gazetted" if "GAZETTED OFFICER" in text else "self" if re.search("self.attested", text, re.IGNORECASE) else "none",
    )
