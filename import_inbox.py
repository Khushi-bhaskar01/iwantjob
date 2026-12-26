"""Import leads you pasted by hand into the "Inbox" tab of the Sheet (from Wellfound, HireDoor, Cutshort, LinkedIn...).

Inbox columns: company, website, email, role, job_link, source, notes, status
Only rows with an empty status are processed. Each gets a status back:
  imported        added to Sheet1 (as "new" if it has an email, else "no_email_checked")
  duplicate       the domain or email is already in Sheet1
  no_mail_server  the email's domain can't receive mail
  bad_email       the email column doesn't look like an email address
  missing_company the company column is empty

Only the company's OWN website is ever fetched (to look for a public email). Job links and job-board
pages (Wellfound, LinkedIn, ...) are never fetched: their terms forbid scraping. Emails are never guessed.
"""
import re
from urllib.parse import urlparse

import config
from find_leads import NOT_COMPANY_DOMAINS, find_email, role_for
from mailcheck import has_mail_server
from sheet import LeadSheet

INBOX_TAB = "Inbox"
INBOX_COLUMNS = ["company", "website", "email", "role", "job_link", "source", "notes", "status"]
# Job boards / ATS / link pages: never fetched, never used as the company's domain.
JOB_BOARD_DOMAINS = NOT_COMPANY_DOMAINS + (
    "wellfound.com", "angel.co", "angellist.com", "hiredoor.com", "cutshort.io", "lnkd.in", "naukri.com",
    "instahyre.com", "internshala.com", "indeed.com", "glassdoor.com", "glassdoor.co.in", "foundit.in",
    "unstop.com", "ycombinator.com", "workatastartup.com", "lever.co", "greenhouse.io", "ashbyhq.com",
    "workable.com", "breezy.hr", "keka.com", "zohorecruit.com", "zohorecruit.in", "google.com", "forms.gle",
    "typeform.com", "x.com", "twitter.com",
)
EMAIL_OK_RE = re.compile(r"^[a-z0-9._%+-]+@[a-z0-9.-]+\.[a-z]{2,}$")


# ---------- pure helpers (unit-tested, no network) -------------------------------------------
def bare_domain(website):
    """'https://www.Acme.com/jobs?utm_source=x, acme.in' -> 'acme.com'. Empty string if nothing usable."""
    url = (website or "").split(",")[0].strip().strip("/").lower()
    if not url:
        return ""
    host = urlparse(url if "://" in url else "https://" + url).hostname or ""
    host = host.strip(".")
    if host.startswith("www."):
        host = host[4:]
    return host if "." in host else ""


def is_job_board(dom):
    return any(dom == d or dom.endswith("." + d) for d in JOB_BOARD_DOMAINS)


def clean_email(email):
    e = (email or "").strip().lower()
    return e[7:] if e.startswith("mailto:") else e


def company_domain(website, email):
    """The company's own domain: from the website, else from a company (non-free-mail) email address."""
    dom = bare_domain(website)
    if dom and not is_job_board(dom):
        return dom
    if "@" in email:
        edom = email.split("@", 1)[1]
        if edom not in config.FREE_MAIL_DOMAINS and not is_job_board(edom):
            return edom
    return ""


def is_duplicate(dom, email, existing_domains, existing_emails):
    return bool((dom and dom in existing_domains) or (email and email in existing_emails))


def build_notes(source, role, job_link, notes):
    parts = [f"Source: {source}" if source else "", f"Role: {role}" if role else "",
             f"Job: {job_link}" if job_link else "", notes]
    return "; ".join(p.strip() for p in parts if p and p.strip())


# ---------- sheet access ------------------------------------------------------------------
def open_inbox(sheet):
    """The Inbox worksheet, created with a header row if it doesn't exist yet."""
    import gspread
    book = sheet.book
    try:
        ws = book.worksheet(INBOX_TAB)
    except gspread.WorksheetNotFound:
        ws = book.add_worksheet(INBOX_TAB, rows=500, cols=len(INBOX_COLUMNS))
        ws.update([INBOX_COLUMNS], "A1", raw=True)
        print(f'Created the "{INBOX_TAB}" tab. Paste leads into it and run again.')
        return ws, INBOX_COLUMNS
    header = [h.strip().lower() for h in ws.row_values(1)]
    if not any(header):
        ws.update([INBOX_COLUMNS], "A1", raw=True)
        header = INBOX_COLUMNS
    missing = [c for c in INBOX_COLUMNS if c not in header]
    if missing:
        raise SystemExit(f'"{INBOX_TAB}" tab is missing columns {missing}. Header must be: {", ".join(INBOX_COLUMNS)}')
    return ws, header


def set_status(ws, header, row_num, rec, status):
    """Write the Inbox status, after checking the row wasn't moved since it was read."""
    def key(vals):
        vals = vals + [""] * (len(header) - len(vals))
        return tuple(vals[header.index(c)].strip().lower() for c in ("company", "website", "email"))
    want = (rec["company"].lower(), rec["website"].lower(), rec["email"].lower())
    if key(ws.row_values(row_num)) != want:
        status_col = header.index("status")
        matches = [i for i, v in enumerate(ws.get_all_values(), start=1)
                   if i > 1 and key(v) == want and not (v[status_col] if len(v) > status_col else "").strip()]
        if len(matches) != 1:
            print(f"  {rec['company']}: Inbox row moved; could not set status '{status}'")
            return
        row_num = matches[0]
    ws.update_cell(row_num, header.index("status") + 1, status)


# ---------- main --------------------------------------------------------------------------
def main():
    sheet = LeadSheet(config.SHEET_ID)
    ws, header = open_inbox(sheet)
    values = ws.get_all_values()
    todo = []
    for i, row in enumerate(values[1:], start=2):
        row = row + [""] * (len(header) - len(row))
        rec = {c: row[header.index(c)].strip() for c in INBOX_COLUMNS}
        if any(rec.values()) and not rec["status"]:
            todo.append((i, rec))
    print(f"{len(todo)} new Inbox rows")
    if not todo:
        return

    rows = sheet.rows()
    existing_domains = {bare_domain(r["website"]) for r in rows if r.get("website")} - {""}
    existing_emails = {r["email"].lower() for r in rows if r.get("email")}
    added = 0

    for row_num, rec in todo:
        name = rec["company"] or rec["website"] or rec["email"]
        email = clean_email(rec["email"])
        if not rec["company"]:
            status = "missing_company"
        elif email and not EMAIL_OK_RE.match(email):
            status = "bad_email"
        else:
            dom = company_domain(rec["website"], email)
            if is_duplicate(dom, email, existing_domains, existing_emails):
                status = "duplicate"
            else:
                if not email and dom:
                    email = find_email(dom)   # the company's own site only; never a guess
                    if email in existing_emails:
                        email = ""
                if email and not has_mail_server(email.split("@", 1)[1]):
                    status = "no_mail_server"
                else:
                    sheet.add_rows([{
                        "company": rec["company"], "website": dom, "email": email,
                        "contact_role": role_for(email) if email else "",
                        "notes": build_notes(rec["source"], rec["role"], rec["job_link"], rec["notes"])[:1000],
                        "status": "new" if email else "no_email_checked",
                    }])
                    added += 1
                    status = "imported"
                    if dom:
                        existing_domains.add(dom)
                    if email:
                        existing_emails.add(email)
        print(f"  {name}: {status}{'  (' + email + ')' if status == 'imported' and email else ''}")
        try:
            set_status(ws, header, row_num, rec, status)
        except Exception as e:
            print(f"  {name}: could not set Inbox status ({e})")
    print(f"Imported {added} rows into Sheet1")


if __name__ == "__main__":
    main()
