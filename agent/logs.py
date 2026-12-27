"""Keeps personal numbers out of the server log, whatever a library decides to print."""
import logging
import re

PERSONAL = re.compile(
    r"\b\d{4}[\s-]?\d{4}[\s-]?\d{4}\b"            # Aadhaar number
    r"|(?<!\d)(?:\+?91[\s-]?)?[6-9]\d{9}\b"       # Indian mobile number
    r"|\b[A-Z]{5}\d{4}[A-Z]\b"                    # PAN
    r"|[\w.+-]+@[\w-]+\.[\w.]+",                  # email address
)


def redact(text):
    return PERSONAL.sub("[REDACTED]", text)


class Redacted(logging.Formatter):
    """Formats a log line as before, then hides personal numbers in it, error traces included."""
    def __init__(self, inner):
        super().__init__()
        self.inner = inner

    def format(self, record):
        return redact(self.inner.format(record))


def redact_server_logs():
    for name in ("uvicorn", "uvicorn.access"):
        for handler in logging.getLogger(name).handlers:
            if not isinstance(handler.formatter, Redacted):
                handler.setFormatter(Redacted(handler.formatter or logging.Formatter()))
