"""Real personal data in the repo is an automatic reject, so fail the build if anything looks like it."""
import re
from pathlib import Path

from agent.photo import UnreadablePhoto, read_photo

DATA = Path(__file__).resolve().parent.parent / "data"

PATTERNS = {
    "Aadhaar-like 12-digit number": r"\b\d{4}\s?\d{4}\s?\d{4}\b",
    "Indian mobile number": r"\b[6-9]\d{9}\b",
    "PAN": r"\b[A-Z]{3}[PCHFATBLJG][A-Z]\d{4}[A-Z]\b",
}


def text_of(f):
    if f.suffix != ".jpg":
        return f.read_text(encoding="utf-8")
    try:
        return read_photo(f.read_bytes())
    except UnreadablePhoto:
        return ""


def test_no_personal_numbers_in_data():
    for f in DATA.rglob("*"):
        if f.is_file():
            text = text_of(f)
            for what, pattern in PATTERNS.items():
                assert not re.search(pattern, text), f"{what} in {f.relative_to(DATA)}"
