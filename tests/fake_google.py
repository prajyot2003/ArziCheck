"""Stands in for Google in tests: gives permission, keeps sheets in memory, and can be told to fail."""
import httpx

from agent.sheets import REVOKE_URL, SCOPE, SHEETS_URL, TOKEN_URL


class FakeGoogle:
    def __init__(self):
        self.sheets = {}         # sheet id -> rows of text
        self.requests = []       # what was asked, as "METHOD last part of the address"
        self.problems = []       # used up one per request: a status code, "lost" (saved, but the answer never arrives) or None
        self.scope = SCOPE
        self.token = "refresh-1"  # the only permission that still works

    def request(self, method, url, headers=None, timeout=None, **kw):
        self.requests.append(f"{method} {url.rsplit('/', 1)[-1]}")
        problem = self.problems.pop(0) if self.problems else None
        if isinstance(problem, int):
            return httpx.Response(problem, json={"error": {"status": "PROBLEM"}})
        status, body = self.answer(method, url, headers or {}, **kw)
        if problem == "lost":
            raise httpx.ReadTimeout("the answer got lost")
        return httpx.Response(status, json=body)

    def answer(self, method, url, headers, data=None, json=None, params=None):
        if url == TOKEN_URL:
            if data["grant_type"] == "authorization_code":
                return 200, {"access_token": "access", "refresh_token": self.token, "scope": self.scope}
            return (200, {"access_token": "access"}) if data["refresh_token"] == self.token else (400, {"error": "invalid_grant"})
        if url == REVOKE_URL:
            self.token = None
            return 200, {}
        assert headers["authorization"] == "Bearer access"
        if url == SHEETS_URL:
            sheet_id = f"sheet-{len(self.sheets) + 1}"
            self.sheets[sheet_id] = [text(row) for row in json["sheets"][0]["data"][0]["rowData"]]
            return 200, {"spreadsheetId": sheet_id, "spreadsheetUrl": f"https://docs.google.com/spreadsheets/d/{sheet_id}/edit"}
        sheet_id = url.removeprefix(SHEETS_URL + "/").split("/")[0].split(":")[0]
        if sheet_id not in self.sheets:
            return 404, {"error": {"status": "NOT_FOUND"}}
        rows = self.sheets[sheet_id]
        if method == "GET":
            return 200, {"spreadsheetId": sheet_id}
        if url.endswith("values:batchGetByDataFilter"):
            return 200, {"valueRanges": [{"valueRange": {"values": [[r[0] for r in rows]]}}]}
        for change in json["requests"]:
            if "appendCells" in change:
                rows.extend(text(r) for r in change["appendCells"]["rows"])
            else:
                rows[change["updateCells"]["start"]["rowIndex"]] = text(change["updateCells"]["rows"][0])
        return 200, {}


def text(row):
    return [cell["userEnteredValue"]["stringValue"] for cell in row["values"]]
