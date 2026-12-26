"""Runs twice each weekday (morning and lunch slots, started by cron-job.org). Checks replies and bounces, sends due follow-ups, then approved emails."""
import argparse
import datetime as dt
import imaplib
import random
import re
import smtplib
import time
from email.message import EmailMessage
from email.utils import formatdate, make_msgid
from zoneinfo import ZoneInfo

import config
from mailcheck import has_mail_server
from sheet import LeadSheet

IST = ZoneInfo("Asia/Kolkata")
# "sending" / "sending_followup" = we were mid-send when something broke. Never retried automatically:
# check your Gmail Sent folder, then set the status to sent / followed_up / approved by hand.
CONTACTED = ("sending", "sent", "sending_followup", "followed_up", "replied", "bounced")


def now():
    return dt.datetime.now(IST)


def parse_ts(s):
    """ISO timestamp from the sheet; a hand-typed one without a timezone is taken as IST."""
    try:
        t = dt.datetime.fromisoformat(s.strip())
    except (ValueError, AttributeError):
        return None
    return t if t.tzinfo else t.replace(tzinfo=IST)


def build_message(to, subject, body, reply_to_id=None, attach=True):
    m = EmailMessage()
    m["From"] = f"{config.SENDER_NAME} <{config.SENDER_EMAIL}>"
    m["To"] = to
    m["Subject"] = subject
    m["Date"] = formatdate(localtime=True)
    mid = make_msgid(domain=config.SENDER_EMAIL.split("@")[1])
    m["Message-ID"] = mid
    if reply_to_id:
        m["In-Reply-To"] = reply_to_id
        m["References"] = reply_to_id
    m.set_content(f"{body}\n\n{config.SIGNATURE}")
    if attach:
        with open(config.RESUME_PATH, "rb") as f:
            m.add_attachment(f.read(), maintype="application", subtype="pdf",
                             filename=config.RESUME_ATTACHMENT_NAME)
    return m, mid


def send(msg):
    if config.DRY_RUN:
        print(f"    [dry run] would send to {msg['To']}: {msg['Subject']}")
        return
    with smtplib.SMTP_SSL("smtp.gmail.com", 465) as s:  # fresh connection per email (gaps are long)
        s.login(config.SENDER_EMAIL, config.GMAIL_APP_PASSWORD)
        s.send_message(msg)


# --- Inbox checks ----------------------------------------------------------------

def all_mail_box(imap):
    """Gmail's 'All Mail' (name varies by language; find it by its \\All flag). Archived replies live here."""
    _, boxes = imap.list()
    for b in boxes or []:
        line = b.decode(errors="ignore")
        if "\\All" in line:
            return line.split(' "/" ')[-1]
    return "INBOX"


def _search(imap, *criteria):
    _, hit = imap.search(None, *criteria)
    return hit[0].split() if hit and hit[0] else []


def thread_has_reply(imap, message_id):
    """True if anyone other than us (and not a bounce) wrote in the thread of our sent email.
    Catches replies from a personal Gmail or a different domain, which a FROM-domain search misses."""
    mid = (message_id or "").strip().strip("<>")
    if not mid:
        return False
    sent = _search(imap, "X-GM-RAW", f'"rfc822msgid:{mid}"')
    if not sent:
        return False
    _, data = imap.fetch(sent[0], "(X-GM-THRID)")
    m = re.search(rb"X-GM-THRID (\d+)", data[0] if isinstance(data[0], bytes) else data[0][0])
    if not m:
        return False
    others = _search(imap, "X-GM-THRID", m.group(1).decode(),
                     "NOT", "FROM", f'"{config.SENDER_EMAIL}"', "NOT", "FROM", '"mailer-daemon"')
    return bool(others)


def check_inbox(sheet, rows):
    """Mark leads as replied (anyone answered in the thread, or anyone from their company wrote) or bounced."""
    waiting = [r for r in rows if r["status"] in ("sent", "followed_up") and parse_ts(r.get("sent_at", ""))]
    if not waiting or config.DRY_RUN:
        return
    imap = imaplib.IMAP4_SSL("imap.gmail.com")
    imap.login(config.SENDER_EMAIL, config.GMAIL_APP_PASSWORD)
    imap.select(all_mail_box(imap), readonly=True)
    try:
        for r in waiting:
            since = parse_ts(r["sent_at"]).strftime("%d-%b-%Y")
            email = r["email"].lower()
            domain = email.split("@")[1]
            # Bounces first: Gmail often threads the bounce with the original, so it must not count as a reply.
            if _search(imap, "FROM", '"mailer-daemon"', "BODY", f'"{email}"', "SINCE", since):
                sheet.update(r, status="bounced")
                r["status"] = "bounced"
                print(f"  bounced: {email}")
                continue
            sender = email if domain in config.FREE_MAIL_DOMAINS else "@" + domain
            if (thread_has_reply(imap, r.get("message_id"))
                    or _search(imap, "FROM", f'"{sender}"', "SINCE", since)):
                sheet.update(r, status="replied", replied_at=now().isoformat(timespec="minutes"))
                r["status"] = "replied"
                print(f"  reply from {r['company']}")
    finally:
        imap.logout()


def due_followups(rows):
    cutoff = now() - dt.timedelta(days=config.FOLLOWUP_AFTER_DAYS)
    out = []
    for r in rows:
        t = parse_ts(r.get("sent_at", ""))
        if r["status"] == "sent" and r.get("message_id") and t and t <= cutoff:
            out.append(r)
    return out


PLACEHOLDER_NAMES = {"test", "tester", "dummy", "sample", "example", "name", "first", "firstname",
                     "contact", "hiring", "team", "hr", "recruiter", "recruiting", "careers", "jobs",
                     "founder", "founders", "admin", "info", "hello", "hi", "support", "sir", "madam",
                     "mr", "mrs", "ms", "dr", "n/a", "na", "none", "unknown", "tbd", "-"}


def followup_body(r):
    first = (r.get("contact_name") or "").strip().split(" ")[0].strip(".,")
    if not first or first.lower() in PLACEHOLDER_NAMES or "@" in first or "{" in first:
        first = "there"
    company = (r.get("company") or "").strip() or "your team"
    return config.FOLLOWUP_TEMPLATE.format(name=first, company=company)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--slot", choices=["morning", "lunch"], required=True)
    ap.add_argument("--max", type=int, default=config.SLOT_SIZE)
    ap.add_argument("--scheduled", action="store_true",
                    help="run came from the cron schedule: only send inside the IST send window")
    args = ap.parse_args()

    # GitHub can start scheduled runs hours late. Never let a late run email people at night.
    t = now()
    if args.scheduled and not (t.weekday() < 5 and config.SEND_WINDOW_START <= t.hour < config.SEND_WINDOW_END):
        print(f"[{args.slot}] {t:%a %Y-%m-%d %H:%M} IST is outside the send window "
              f"(Mon-Fri {config.SEND_WINDOW_START}:00-{config.SEND_WINDOW_END}:00 IST); not sending.")
        return

    sheet = LeadSheet(config.SHEET_ID)
    mark = (lambda *a, **k: None) if config.DRY_RUN else sheet.update
    rows = sheet.rows()

    # If the inbox check fails we can't tell who replied, so skip follow-ups this run but still send new emails.
    try:
        check_inbox(sheet, rows)
        inbox_ok = True
    except Exception as e:
        inbox_ok = False
        print(f"  WARNING inbox check failed, skipping follow-ups this run: {e}")

    followups = [(r, "followup") for r in due_followups(rows)] if inbox_ok else []
    new_items = []
    contacted = {r["email"].lower() for r in rows if r["status"] in CONTACTED and r.get("email")}
    for r in rows:
        if r["status"] != "approved" or not r.get("email"):
            continue
        if r["email"].lower() in contacted:
            try:
                mark(r, status="duplicate")
            except Exception as e:
                print(f"  could not mark duplicate {r['email']}: {e}")
            continue
        if not has_mail_server(r["email"].split("@")[-1]):
            try:
                mark(r, status="no_mail_server", error="domain has no mail server; skipped to avoid a bounce")
            except Exception as e:
                print(f"  could not mark no_mail_server {r['email']}: {e}")
            continue
        if r.get("subject") and r.get("body"):
            new_items.append((r, "new"))
            contacted.add(r["email"].lower())

    # New emails come first; follow-ups get at most MAX_FOLLOWUPS_PER_SLOT places,
    # plus any places left over when there aren't enough new emails.
    n_fu = min(len(followups), config.MAX_FOLLOWUPS_PER_SLOT, args.max)
    n_new = min(len(new_items), args.max - n_fu)
    n_fu = min(len(followups), args.max - n_new)
    queue = new_items[:n_new] + followups[:n_fu]
    print(f"[{args.slot}] {now():%Y-%m-%d %H:%M} IST: sending {n_new} new + {n_fu} follow-ups "
          f"({len(new_items) - n_new} new and {len(followups) - n_fu} follow-ups still waiting)")

    for i, (r, kind) in enumerate(queue):
        if kind == "new":
            msg, mid = build_message(r["email"], r["subject"], r["body"])
            lock, done = "sending", dict(status="sent", sent_at=None, message_id=mid, error="")
            back = "approved"
        else:
            subj = r["subject"] if r["subject"].lower().startswith("re:") else "Re: " + r["subject"]
            msg, _ = build_message(r["email"], subj, followup_body(r), reply_to_id=r["message_id"], attach=False)
            lock, done = "sending_followup", dict(status="followed_up", followup_at=None)
            back = "sent"

        # 1) Lock the row before sending. If this write fails, we haven't sent anything: safe to skip.
        try:
            mark(r, status=lock)
        except Exception as e:
            print(f"  SKIPPED {r['company']}: could not lock row ({e})")
            continue
        # 2) Send. If Gmail refuses, unlock so it's retried next slot.
        try:
            send(msg)
        except Exception as e:
            print(f"  FAILED {r['company']}: {e}")
            try:
                mark(r, status=back, error=str(e)[:300])
            except Exception as e2:
                print(f"    and could not unlock row (left as '{lock}'): {e2}")
        else:
            # 3) Record it. If this write fails the row stays locked, so it is NEVER sent twice.
            stamp = now().isoformat(timespec="minutes")
            fields = {k: (stamp if v is None else v) for k, v in done.items()}
            try:
                mark(r, **fields)
                print(f"  {kind}: {r['company']} <{r['email']}>")
            except Exception as e:
                print(f"  SENT {r['company']} but could not record it (row left as '{lock}'): {e}")
        if i < len(queue) - 1 and not config.DRY_RUN:
            time.sleep(random.randint(config.MIN_GAP_SEC, config.MAX_GAP_SEC))


if __name__ == "__main__":
    main()
