"""Vercel serverless function: GET /api/data -> the lead rows as JSON, behind a password.

Env vars (set in Vercel -> Project -> Settings -> Environment Variables):
  SHEET_ID                     same as the GitHub secret
  GOOGLE_SERVICE_ACCOUNT_JSON  same as the GitHub secret (the whole JSON)
  DASHBOARD_PASSWORD           a long random password; the page asks for it
"""
import base64
import hmac
import json
import os
from http.server import BaseHTTPRequestHandler

import gspread

FIELDS = [
    "company", "website", "contact_name", "contact_role", "email", "status",
    "fit_score", "fit_reason", "subject", "body", "sent_at", "followup_at", "replied_at", "error",
]


def service_account_creds():
    """Parse the key from the env var. Accepts the raw JSON file contents (optionally wrapped in quotes)
    or the file base64-encoded (`base64 -w0 key.json`), which avoids copy-paste mangling."""
    raw = os.environ.get("GOOGLE_SERVICE_ACCOUNT_JSON", "").strip()
    if len(raw) >= 2 and raw[0] == raw[-1] and raw[0] in "'\"" and raw[1:-1].strip().startswith("{"):
        raw = raw[1:-1].strip()
    if raw and not raw.startswith("{"):
        try:
            raw = base64.b64decode(raw).decode().strip()
        except Exception:
            pass
    # Some env-var editors drop the outer braces of pasted multi-line JSON
    # (value then starts like `type": "service_account", ...`). Try putting them back.
    attempts = [raw]
    if raw and not raw.startswith("{"):
        attempts += ['{"' + raw.lstrip('"') + "}", "{" + raw + "}"]
    for candidate in attempts[1:]:
        try:
            fixed = json.loads(candidate)
            if isinstance(fixed, dict) and fixed.get("type") == "service_account":
                raw = candidate
                break
        except json.JSONDecodeError:
            pass
    try:
        creds = json.loads(raw)
    except json.JSONDecodeError as e:
        # Never echo the key itself; just enough shape to debug the paste.
        raise RuntimeError(
            f"GOOGLE_SERVICE_ACCOUNT_JSON is not valid JSON ({e.msg} at line {e.lineno}). "
            f"It is {len(raw)} chars, starts with {raw[:1]!r}, ends with {raw[-1:]!r}. "
            "Paste the whole key file, from the first { to the last }."
        ) from None
    if creds.get("type") != "service_account" or "private_key" not in creds:
        raise RuntimeError("GOOGLE_SERVICE_ACCOUNT_JSON parsed, but it is not a service-account key file")
    return creds


def load_rows():
    gc = gspread.service_account_from_dict(service_account_creds())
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
