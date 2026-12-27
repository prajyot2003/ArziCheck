"""Google Sheets over plain HTTPS: get permission, make the register sheet, write a row once.

The permission asked for (drive.file) covers only files this app creates, so it can't open anything else in the operator's Drive.
"""
import base64
import hashlib
import os
import random
import time

import httpx
from cryptography.fernet import Fernet, InvalidToken

SCOPE = "https://www.googleapis.com/auth/drive.file"
TOKEN_URL = "https://oauth2.googleapis.com/token"
REVOKE_URL = "https://oauth2.googleapis.com/revoke"
SHEETS_URL = "https://sheets.googleapis.com/v4/spreadsheets"
TRIES = 5     # waits of about 1, 2, 4 and 8 seconds in between, as Google's usage limits page advises
TAB = 0       # the id of the register tab. It stays the same when the operator renames or moves the tab


class SheetError(Exception):
    """Google refused. Trying again right away won't help."""


class Busy(SheetError):
    """Google is busy or can't be reached. Worth another try."""


class SignInExpired(SheetError):
    """The operator took the permission back, or it ran out. They have to connect again."""


def available():
    return bool(os.environ.get("GOOGLE_CLIENT_ID") and os.environ.get("GOOGLE_CLIENT_SECRET"))


# --- the saved permission ---

def box():
    # The key comes from the client secret, so there is no extra key to set up. A new client secret means connecting again.
    return Fernet(base64.urlsafe_b64encode(hashlib.sha256(b"sheet permission " + os.environ["GOOGLE_CLIENT_SECRET"].encode()).digest()))


def lock(token):
    """Encrypt a token for the database."""
    return box().encrypt(token.encode()).decode()


def unlock(token):
    try:
        return box().decrypt(token.encode()).decode()
    except InvalidToken:
        raise SignInExpired("the saved permission can't be decrypted") from None


# --- talking to Google ---

def ask(method, url, token=None, **kwargs):
    """One request. Says what went wrong without quoting the request, because it holds names or tokens."""
    try:
        r = httpx.request(method, url, headers={"authorization": f"Bearer {token}"} if token else None, timeout=15, **kwargs)
    except httpx.TransportError as e:
        raise Busy(type(e).__name__) from None
    if r.status_code == 429 or r.status_code >= 500:
        raise Busy(f"Google answered {r.status_code}")
    return r


def refused(r):
    """The error to raise for an answer that isn't a success, with Google's own short code for it."""
    try:
        error = r.json()["error"]
        code = error if isinstance(error, str) else error["status"]
    except (ValueError, KeyError, TypeError):
        code = "no reason given"
    return (SignInExpired if code in ("invalid_grant", "UNAUTHENTICATED") else SheetError)(f"Google answered {r.status_code}, {code}")


def patiently(step):
    """Run a step again while Google is busy, waiting longer each time."""
    for n in range(TRIES):
        try:
            return step()
        except Busy:
            if n == TRIES - 1:
                raise
            time.sleep(2 ** n + random.random())


def get_token(**fields):
    def step():
        r = ask("POST", TOKEN_URL, data={"client_id": os.environ["GOOGLE_CLIENT_ID"],
                                         "client_secret": os.environ["GOOGLE_CLIENT_SECRET"], **fields})
        if r.status_code != 200:
            raise refused(r)
        return r.json()
    return patiently(step)


def exchange_code(code, redirect_uri):
    """Trade the one-time code from Google's permission page for a lasting token."""
    got = get_token(grant_type="authorization_code", code=code, redirect_uri=redirect_uri)
    if SCOPE not in got.get("scope", "").split() or not got.get("refresh_token"):
        raise SheetError("the permission was not given")
    return got["refresh_token"]


def access_token(refresh_token):
    """A token that works for an hour. ponytail: a new one for each write, keep it if writes ever become frequent."""
    return get_token(grant_type="refresh_token", refresh_token=refresh_token)["access_token"]


def revoke(refresh_token):
    try:
        ask("POST", REVOKE_URL, data={"token": refresh_token})
    except Busy:
        pass  # our copy is gone already, and the operator can also remove the app in their Google account


# --- the sheet ---

def cells(values):
    # stringValue is never read as a formula, so a name that starts with "=" stays a name.
    return {"values": [{"userEnteredValue": {"stringValue": v}} for v in values]}


def create(token, title, columns):
    """Make the register sheet in the operator's Drive. Returns its id and address."""
    header = cells(columns)
    for cell in header["values"]:
        cell["userEnteredFormat"] = {"textFormat": {"bold": True}}
    tab = {"properties": {"sheetId": TAB, "title": "Register", "gridProperties": {"frozenRowCount": 1}}, "data": [{"rowData": [header]}]}

    def step():
        r = ask("POST", SHEETS_URL, token, json={"properties": {"title": title}, "sheets": [tab]})
        if r.status_code != 200:
            raise refused(r)
        return r.json()["spreadsheetId"], r.json()["spreadsheetUrl"]
    return patiently(step)


def exists(token, sheet_id):
    """False once the operator has deleted the sheet for good, or connected another Google account that can't open it."""
    # ponytail: a sheet in the bin still counts as there. Telling the difference takes the Drive API as well.
    return patiently(lambda: ask("GET", f"{SHEETS_URL}/{sheet_id}", token, params={"fields": "spreadsheetId"})).status_code not in (403, 404)


def save_row(token, sheet_id, row):
    """Write one row, known by the id in its first cell: over the old row if there is one, otherwise at the end.

    Every try looks for the id first. If Google saved the row but its answer got lost, the next try finds it, so nothing doubles.
    """
    def step():
        column = {"dataFilters": [{"gridRange": {"sheetId": TAB, "startColumnIndex": 0, "endColumnIndex": 1}}], "majorDimension": "COLUMNS"}
        r = ask("POST", f"{SHEETS_URL}/{sheet_id}/values:batchGetByDataFilter", token, json=column)
        if r.status_code != 200:
            raise refused(r)
        ids = (r.json()["valueRanges"][0]["valueRange"].get("values") or [[]])[0]
        write = {"rows": [cells(row)], "fields": "userEnteredValue"}
        if row[0] in ids:
            change = {"updateCells": {**write, "start": {"sheetId": TAB, "rowIndex": ids.index(row[0]), "columnIndex": 0}}}
        else:
            change = {"appendCells": {**write, "sheetId": TAB}}
        r = ask("POST", f"{SHEETS_URL}/{sheet_id}:batchUpdate", token, json={"requests": [change]})
        if r.status_code != 200:
            raise refused(r)
    patiently(step)
