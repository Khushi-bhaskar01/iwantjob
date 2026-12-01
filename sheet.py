"""Google Sheet = the database. One row per lead."""
import json
import os

import gspread
from gspread.utils import rowcol_to_a1

COLUMNS = [
    "company", "website", "contact_name", "contact_role", "email", "notes",
    "status", "fit_score", "fit_reason", "subject", "body",
    "sent_at", "message_id", "followup_at", "replied_at", "error",
]


class LeadSheet:
    def __init__(self, sheet_id):
        if not sheet_id:
            raise SystemExit("SHEET_ID is not set.")
        creds = json.loads(os.environ["GOOGLE_SERVICE_ACCOUNT_JSON"])
        gc = gspread.service_account_from_dict(creds)
        self.ws = gc.open_by_key(sheet_id).sheet1
        self.header = [h.strip() for h in self.ws.row_values(1)]
        missing = [c for c in COLUMNS if c not in self.header]
        if missing:
            raise SystemExit(f"Sheet is missing columns {missing}. Copy the header row from leads_template.csv.")

    def rows(self):
        values = self.ws.get_all_values()
        out = []
        for i, row in enumerate(values[1:], start=2):
            row = row + [""] * (len(self.header) - len(row))
            rec = {h: row[j].strip() for j, h in enumerate(self.header) if h}
            if not any(rec.values()):
                continue
            rec["status"] = rec.get("status", "").lower()
            rec["_row"] = i
            out.append(rec)
        return out

    def update(self, row_num, **fields):
        data = [
            {"range": rowcol_to_a1(row_num, self.header.index(k) + 1), "values": [[str(v)]]}
            for k, v in fields.items()
        ]
        self.ws.batch_update(data, raw=True)

    def add_rows(self, records):
        if records:
            values = [[str(rec.get(h, "")) for h in self.header] for rec in records]
            self.ws.append_rows(values)