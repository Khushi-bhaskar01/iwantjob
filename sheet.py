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


class RowMoved(Exception):
    """The lead's row can't be found reliably (sheet was sorted/edited and the email is ambiguous or gone)."""


class LeadSheet:
    def __init__(self, sheet_id):
        if not sheet_id:
            raise SystemExit("SHEET_ID is not set.")
        creds = json.loads(os.environ["GOOGLE_SERVICE_ACCOUNT_JSON"])
        gc = gspread.service_account_from_dict(creds)
        self.book = gc.open_by_key(sheet_id)   # the whole spreadsheet (import_inbox.py uses its Inbox tab)
        self.ws = self.book.sheet1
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

    def locate(self, lead):
        """Current row number of `lead`, re-checked against the live sheet by email.

        Rows are read once at the start of a run, but you may sort/insert/delete rows while a run is
        in progress. Writing to a stale row number would mark the wrong lead, so verify first.
        """
        email = (lead.get("email") or "").strip().lower()
        if not email:
            raise RowMoved(f"{lead.get('company')}: no email to verify the row with")
        col = self.ws.col_values(self.header.index("email") + 1)
        matches = [i for i, v in enumerate(col, start=1) if i > 1 and v.strip().lower() == email]
        if lead["_row"] in matches:
            return lead["_row"]
        if len(matches) == 1:
            lead["_row"] = matches[0]   # row moved; follow it
            return matches[0]
        raise RowMoved(f"{email}: row moved and {len(matches)} rows now match; not writing")

    def update(self, lead, **fields):
        row_num = self.locate(lead)
        data = [
            {"range": rowcol_to_a1(row_num, self.header.index(k) + 1), "values": [[str(v)]]}
            for k, v in fields.items()
        ]
        self.ws.batch_update(data, raw=True)

    def update_row(self, row_num, expect_company, **fields):
        """Like update(), for rows with no email yet: verify by company name instead."""
        col = self.ws.col_values(self.header.index("company") + 1)
        want = expect_company.strip().lower()
        if not (row_num <= len(col) and col[row_num - 1].strip().lower() == want):
            matches = [i for i, v in enumerate(col, start=1) if i > 1 and v.strip().lower() == want]
            if len(matches) != 1:
                raise RowMoved(f"{expect_company}: row moved and {len(matches)} rows now match; not writing")
            row_num = matches[0]
        data = [
            {"range": rowcol_to_a1(row_num, self.header.index(k) + 1), "values": [[str(v)]]}
            for k, v in fields.items()
        ]
        self.ws.batch_update(data, raw=True)

    def add_rows(self, records):
        if records:
            values = [[str(rec.get(h, "")) for h in self.header] for rec in records]
            self.ws.append_rows(values)
