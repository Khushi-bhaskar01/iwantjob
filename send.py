"""Runs at 10:00 and 13:00 IST. Checks replies and bounces, sends due follow-ups, then approved emails."""
import argparse
import datetime as dt
import imaplib
import random
import smtplib
import time
from email.message import EmailMessage
from email.utils import formatdate, make_msgid
from zoneinfo import ZoneInfo

import config
from sheet import LeadSheet

IST = ZoneInfo("Asia/Kolkata")
CONTACTED = ("sent", "followed_up", "replied", "bounced")


def now():
    return dt.datetime.now(IST)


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


def check_inbox(sheet, rows):
    """Mark leads as replied (anyone from their company wrote back) or bounced."""
    waiting = [r for r in rows if r["status"] in ("sent", "followed_up") and r.get("sent_at")]
    if not waiting or config.DRY_RUN:
        return
    imap = imaplib.IMAP4_SSL("imap.gmail.com")
    imap.login(config.SENDER_EMAIL, config.GMAIL_APP_PASSWORD)
    imap.select("INBOX", readonly=True)
    for r in waiting:
        since = dt.datetime.fromisoformat(r["sent_at"]).strftime("%d-%b-%Y")
        email = r["email"].lower()
        domain = email.split("@")[1]
        sender = email if domain in config.FREE_MAIL_DOMAINS else "@" + domain
        _, hit = imap.search(None, f'(FROM "{sender}" SINCE {since})')
        if hit and hit[0].split():
            sheet.update(r["_row"], status="replied", replied_at=now().isoformat(timespec="minutes"))
            r["status"] = "replied"
            print(f"  reply from {r['company']}")
            continue
        _, bounce = imap.search(None, f'(FROM "mailer-daemon" BODY "{email}" SINCE {since})')
        if bounce and bounce[0].split():
            sheet.update(r["_row"], status="bounced")
            r["status"] = "bounced"
            print(f"  bounced: {email}")
    imap.logout()


def due_followups(rows):
    cutoff = now() - dt.timedelta(days=config.FOLLOWUP_AFTER_DAYS)
    return [r for r in rows
            if r["status"] == "sent" and r.get("message_id") and r.get("sent_at")
            and dt.datetime.fromisoformat(r["sent_at"]) <= cutoff]


def followup_body(r):
    first = (r.get("contact_name") or "").split(" ")[0] or "there"
    return config.FOLLOWUP_TEMPLATE.format(first_name=first)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--slot", choices=["morning", "lunch"], required=True)
    ap.add_argument("--max", type=int, default=config.SLOT_SIZE)
    args = ap.parse_args()

    sheet = LeadSheet(config.SHEET_ID)
    mark = (lambda *a, **k: None) if config.DRY_RUN else sheet.update
    rows = sheet.rows()
    check_inbox(sheet, rows)

    queue = [(r, "followup") for r in due_followups(rows)]
    contacted = {r["email"].lower() for r in rows if r["status"] in CONTACTED}
    for r in rows:
        if r["status"] != "approved" or not r.get("email"):
            continue
        if r["email"].lower() in contacted:
            mark(r["_row"], status="duplicate")
            continue
        if r.get("subject") and r.get("body"):
            queue.append((r, "new"))
            contacted.add(r["email"].lower())
    queue = queue[: args.max]
    print(f"[{args.slot}] {now():%Y-%m-%d %H:%M} IST: sending {len(queue)}")

    for i, (r, kind) in enumerate(queue):
        try:
            if kind == "new":
                msg, mid = build_message(r["email"], r["subject"], r["body"])
                send(msg)
                mark(r["_row"], status="sent", sent_at=now().isoformat(timespec="minutes"),
                     message_id=mid, error="")
            else:
                subj = r["subject"] if r["subject"].lower().startswith("re:") else "Re: " + r["subject"]
                msg, _ = build_message(r["email"], subj, followup_body(r),
                                       reply_to_id=r["message_id"], attach=False)
                send(msg)
                mark(r["_row"], status="followed_up", followup_at=now().isoformat(timespec="minutes"))
            print(f"  {kind}: {r['company']} <{r['email']}>")
        except Exception as e:
            mark(r["_row"], error=str(e)[:300])
            print(f"  FAILED {r['company']}: {e}")
        if i < len(queue) - 1 and not config.DRY_RUN:
            time.sleep(random.randint(config.MIN_GAP_SEC, config.MAX_GAP_SEC))


if __name__ == "__main__":
    main()
