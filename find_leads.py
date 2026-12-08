"""Nightly: find leads and their emails.

1. Re-checks rows marked "no_email" (a few per night) with a deeper search.
2. Adds new Indian YC startups from the public YC company dataset.

For every company it:
  - reads the company's YC page for founder names (YC pages list founders publicly),
  - searches more pages of the company's own site, including emails hidden by Cloudflare
    and written as "name [at] company [dot] com",
  - if no public email exists, guesses the founder's address as firstname@company-domain.
    Guessed rows are marked "Founder (guessed email)" in contact_role so you can see them
    before approving; if a guess is wrong, Gmail bounces it and send.py marks the row "bounced".

Companies where nothing is found get status "no_email_checked": look up the founder yourself
(LinkedIn, the company site), fill in `email`, and clear the status.
"""
import html
import json
import re
import unicodedata
from urllib.parse import urlparse

import requests

import config
from mailcheck import has_mail_server
from sheet import LeadSheet

YC_DATA_URL = "https://raw.githubusercontent.com/yc-oss/api/main/companies/all.json"
YC_PAGE_URL = "https://www.ycombinator.com/companies/{slug}"
HTTP_HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; personal-job-outreach/1.0)"}
PAGES = ["", "/careers", "/jobs", "/contact", "/contact-us", "/about", "/about-us", "/team", "/company"]
EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
OBFUSCATED_RE = re.compile(
    r"([A-Za-z0-9._%+-]+)\s*[\[\(\{]\s*at\s*[\]\)\}]\s*([A-Za-z0-9-]+(?:\s*[\[\(\{]\s*dot\s*[\]\)\}]\s*[A-Za-z0-9-]+)+)",
    re.I)
CFEMAIL_RE = re.compile(r'data-cfemail="([0-9a-fA-F]+)"|/cdn-cgi/l/email-protection#([0-9a-fA-F]+)')

# Best first. Anything not listed (e.g. rahul@company.com) ranks between these two groups.
TOP = ["founders", "founder", "ceo", "careers", "career", "jobs", "hiring", "hr", "talent", "recruit", "people"]
GENERIC = ["team", "hello", "hi", "contact", "info"]
BLOCKED = ("noreply", "no-reply", "donotreply", "privacy", "legal", "abuse", "support", "help", "sales",
           "security", "press", "media", "grievance", "nodal", "compliance", "dpo", "billing", "accounts",
           "partner", "investor", "feedback", "complaint", "example", "test", "care", "admissions", "admin", "refund")
HIRING = ("careers", "career", "jobs", "hiring", "hr", "talent", "recruit", "people")
GUESSED_ROLE = "Founder (guessed email)"
# Websites that are app-store or link pages, not the company's own domain: never guess emails there.
NOT_COMPANY_DOMAINS = ("play.google.com", "apps.apple.com", "linktr.ee", "linkedin.com", "notion.site",
                       "medium.com", "github.com", "bit.ly", "wa.me", "instagram.com", "facebook.com")
FLUSH_EVERY = 5   # write new rows to the sheet in small batches, so a timeout doesn't lose the night's work


# ---------- helpers -----------------------------------------------------------------------
def first_url(website):
    return website.split(",")[0].strip()


def domain(url):
    url = first_url(url)
    host = urlparse(url if "://" in url else "https://" + url).netloc.lower()
    return host[4:] if host.startswith("www.") else host


def is_india(c):
    # Match "India" as a whole location part; a plain substring check also matches "Indiana" / "Indianapolis".
    parts = [p.strip() for p in re.split(r"[,;]", c.get("all_locations") or "")]
    return "India" in (c.get("regions") or []) or "India" in parts


def get(url, timeout=8):
    try:
        r = requests.get(url, headers=HTTP_HEADERS, timeout=timeout)
        return r.text if r.status_code == 200 else ""
    except requests.RequestException:
        return ""


def decode_cfemail(hexstr):
    try:
        key = int(hexstr[:2], 16)
        return "".join(chr(int(hexstr[i:i + 2], 16) ^ key) for i in range(2, len(hexstr), 2))
    except ValueError:
        return ""


def emails_in(text):
    found = set(EMAIL_RE.findall(text))
    for a, b in CFEMAIL_RE.findall(text):
        e = decode_cfemail(a or b)
        if "@" in e:
            found.add(e)
    for local, rest in OBFUSCATED_RE.findall(text):
        found.add(local + "@" + re.sub(r"\s*[\[\(\{]\s*dot\s*[\]\)\}]\s*", ".", rest, flags=re.I))
    # Drop junk glued to the front by escaped HTML/JS, e.g. "u003erahul@x.com" or "20hello@x.com".
    return {re.sub(r"^(?:u00[0-9a-f]{2}|x[0-9a-f]{2}|20)+(?=[a-z])", "", e.lower().strip(".")) for e in found}


def _kind(local, prefixes):
    """Does this mailbox name look like one of `prefixes`? 'hr' / 'hr.team' yes, 'hrithik' no."""
    return any(local == p or re.match(re.escape(p) + r"(s)?([._+-]|$)", local) for p in prefixes)


def rank(email):
    local = email.split("@")[0]
    for i, p in enumerate(TOP):
        if _kind(local, [p]):
            return i
    for i, p in enumerate(GENERIC):
        if _kind(local, [p]):
            return len(TOP) + 1 + i
    return len(TOP)


def role_for(email):
    local = email.split("@")[0]
    if _kind(local, ("founder", "founders", "ceo")):
        return "Founders inbox"
    if _kind(local, HIRING):
        return "Hiring inbox"
    if _kind(local, GENERIC):
        return "General inbox"
    return "Team member"


def ascii_name(s):
    return unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower()


# ---------- the three lookups -----------------------------------------------------------
def find_email(website):
    url = first_url(website)
    base = (url if url.startswith("http") else "https://" + url).rstrip("/")
    dom = domain(website)
    found = set()
    for path in PAGES:
        for e in emails_in(get(base + path)):
            local, edom = e.split("@", 1)
            if (edom == dom or edom.endswith("." + dom)) and not any(b in local for b in BLOCKED):
                found.add(e)
        if any(rank(e) < len(TOP) for e in found):
            break  # already have a founder/careers-type address
    return sorted(found, key=rank)[0] if found else ""


def _walk(obj):
    if isinstance(obj, dict):
        yield obj
        for v in obj.values():
            yield from _walk(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from _walk(v)


def founders_from_yc(slug, partners=()):
    """Founder names and titles from the company's public YC page (YC partners excluded)."""
    if not slug:
        return []
    page = get(YC_PAGE_URL.format(slug=slug), timeout=12)
    if not page:
        return []
    people = []
    m = re.search(r'data-page="([^"]+)"', page)
    if m:
        try:
            data = json.loads(html.unescape(m.group(1)))
            for d in _walk(data):
                if isinstance(d.get("founders"), list):
                    for f in d["founders"]:
                        if isinstance(f, dict) and f.get("full_name"):
                            people.append({"name": f["full_name"], "title": f.get("title") or ""})
                    break
        except (ValueError, TypeError):
            pass
    if not people:  # fallback if YC changes its page format
        for name in re.findall(r'"full_name"\s*:\s*"([^"]+)"', html.unescape(page)):
            people.append({"name": name, "title": ""})
    partner_names = {str(x).strip().lower() for x in (partners or []) if str(x).strip()}
    seen, out = set(), []
    for p in people:
        if p["name"].strip().lower() in partner_names:
            continue  # the page also lists the batch's YC partners
        if p["name"] not in seen:
            seen.add(p["name"])
            out.append(p)
    return out


def pick_founder(founders):
    for f in founders:
        if re.search(r"\b(ceo|chief executive)\b", f["title"], re.I):
            return f
    return founders[0] if founders else None


def resolve(website, slug, partners=()):
    """Return (email, contact_name, contact_role) or ('', '', '')."""
    founders = founders_from_yc(slug, partners) if config.USE_YC_FOUNDERS else []
    email = find_email(website)
    if email:
        local = email.split("@")[0]
        for f in founders:  # is the public email one of the founders?
            first = re.sub(r"[^a-z]", "", ascii_name(f["name"].split()[0]))
            if len(first) >= 3 and local.startswith(first):
                return email, f["name"], f"Founder ({f['title'] or 'YC page'})"
        return email, "", role_for(email)  # a real inbox beats a guess
    f = pick_founder(founders)
    dom = domain(website)
    if any(dom == d or dom.endswith("." + d) for d in NOT_COMPANY_DOMAINS):
        return "", "", ""
    if f and config.GUESS_FOUNDER_EMAILS and has_mail_server(dom):
        first = re.sub(r"[^a-z]", "", ascii_name(f["name"].split()[0]))
        if len(first) >= 2:
            return f"{first}@{dom}", f["name"], GUESSED_ROLE
    return "", "", ""


# ---------- main ------------------------------------------------------------------------
def notes_for(c):
    return "; ".join(x for x in [
        f"YC {c.get('batch', '')}".strip(),
        c.get("one_liner", ""),
        ", ".join(c.get("industries") or []),
        f"team ~{c.get('team_size')}" if c.get("team_size") else "",
        "listed as hiring on YC" if c.get("isHiring") else "",
    ] if x)[:500]


def main():
    sheet = LeadSheet(config.SHEET_ID)
    rows = sheet.rows()
    data = requests.get(YC_DATA_URL, timeout=60).json()
    by_domain = {domain(c["website"]): c for c in data if c.get("website")}

    # 1. Re-check rows that had no email.
    retry = [r for r in rows if r["status"] == "no_email" and r.get("website")][: config.RESCAN_PER_DAY]
    print(f"Re-checking {len(retry)} companies that had no email")
    for r in retry:
        c = by_domain.get(domain(r["website"]), {})
        email, name, role = resolve(r["website"], c.get("slug"), c.get("partners"))
        try:
            # These rows have no email yet, so the row can't be re-verified by email: write it straight away,
            # right after reading it, by its row number.
            sheet.update_row(r["_row"], expect_company=r["company"],
                             **(dict(email=email, contact_name=name, contact_role=role, status="new")
                                if email else dict(status="no_email_checked")))  # don't re-check it every night
        except Exception as e:
            print(f"  {r['company']}: could not update row ({e})")
            continue
        print(f"  {r['company']}: {email or 'still nothing'}{'  [' + name + ']' if name else ''}")

    # 2. Add new companies.
    existing = {domain(r["website"]) for r in rows if r.get("website")}
    existing_emails = {r["email"].lower() for r in rows if r.get("email")}
    pool = [c for c in data
            if c.get("status") == "Active" and c.get("website") and is_india(c)
            and config.MIN_TEAM_SIZE <= (c.get("team_size") or 0) <= config.MAX_TEAM_SIZE
            and domain(c["website"]) not in existing]
    pool.sort(key=lambda c: (not c.get("isHiring"), c.get("team_size") or 999))
    print(f"{len(pool)} Indian YC startups not yet in your sheet")

    batch, added, with_email = [], 0, 0
    for c in pool[: config.LEAD_SCAN_LIMIT]:
        if with_email >= config.LEADS_PER_DAY:
            break
        email, name, role = resolve(c["website"], c.get("slug"), c.get("partners"))
        if email in existing_emails:
            email, name, role = "", "", ""
        batch.append({
            "company": c["name"], "website": first_url(c["website"]), "contact_name": name,
            "contact_role": role, "email": email, "notes": notes_for(c),
            "status": "new" if email else "no_email_checked",
        })
        existing_emails.add(email)
        with_email += bool(email)
        print(f"  {c['name']}: {email or 'no email'}{'  [' + name + ']' if name else ''}")
        if len(batch) >= FLUSH_EVERY:
            sheet.add_rows(batch); added += len(batch); batch = []

    sheet.add_rows(batch); added += len(batch)
    print(f"Added {added} rows ({with_email} with email)")


if __name__ == "__main__":
    main()
