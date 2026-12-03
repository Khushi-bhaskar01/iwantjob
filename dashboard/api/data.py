"""Vercel serverless function: GET /api/data -> the lead rows as JSON, behind a password.

Env vars (set in Vercel -> Project -> Settings -> Environment Variables):
  SHEET_ID                     same as the GitHub secret
  GOOGLE_SERVICE_ACCOUNT_JSON  same as the GitHub secret (the whole JSON)
  DASHBOARD_PASSWORD           a long random password; the page asks for it
"""
import hmac
import json
import os
from http.server import BaseHTTPRequestHandler

import gspread

FIELDS = [
    "company", "website", "contact_name", "contact_role", "email", "status",
    "fit_score", "fit_reason", "subject", "body", "sent_at", "followup_at", "replied_at", "error",
]


def load_rows():
    gc = gspread.service_account_from_dict(json.loads(os.environ["GOOGLE_SERVICE_ACCOUNT_JSON"]))
    values = gc.open_by_key(os.environ["SHEET_ID"]).sheet1.get_all_values()
    if not values:
        return []
    header = [h.strip() for h in values[0]]
    out = []
    for row in values[1:]:
        rec = {h: (row[i].strip() if i < len(row) else "") for i, h in enumerate(header) if h in FIELDS}
        if any(rec.values()):
            rec["status"] = rec.get("status", "").lower() or "new"
            out.append(rec)
    return out


class handler(BaseHTTPRequestHandler):
    def _send(self, code, payload):
        body = json.dumps(payload).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        expected = os.environ.get("DASHBOARD_PASSWORD", "")
        given = self.headers.get("Authorization", "").removeprefix("Bearer ").strip()
        if not expected:
            return self._send(500, {"error": "DASHBOARD_PASSWORD is not set on the server"})
        if not hmac.compare_digest(given.encode(), expected.encode()):
            return self._send(401, {"error": "wrong password"})
        try:
            self._send(200, {"rows": load_rows()})
        except Exception as e:
            self._send(500, {"error": f"could not read the sheet: {e}"[:300]})
