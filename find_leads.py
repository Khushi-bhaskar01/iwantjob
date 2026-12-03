"""Nightly: pick Indian startups from the public YC company dataset, find a public hiring/contact
email on each company's own website, and add them to the Sheet as new leads.

Companies where no email is found are added with status "no_email" so you can look up the
founder yourself (founder emails get the best replies), fill in `email`, and set status to blank.
"""
import re
from urllib.parse import urlparse

import requests

import config
from sheet import LeadSheet

YC_DATA_URL = "https://raw.githubusercontent.com/yc-oss/api/main/companies/all.json"
HTTP_HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; personal-job-outreach/1.0)"}
PAGES = ["", "/careers", "/jobs", "/contact", "/contact-us", "/about", "/about-us"]
EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")

# Best first. Anything not listed (e.g. rahul@company.com) ranks between these two groups.
TOP = ["founders", "founder", "ceo", "careers", "career", "jobs", "hiring", "hr", "talent", "recruit", "people"]
GENERIC = ["team", "hello", "hi", "contact", "info"]
BLOCKED = ("noreply", "no-reply", "donotreply", "privacy", "legal", "abuse", "support", "help", "sales",
           "security", "press", "media", "grievance", "nodal", "compliance", "dpo", "billing", "accounts",
           "partner", "investor", "feedback", "complaint", "example", "test")


def domain(url):
    host = urlparse(url if "://" in url else "https://" + url).netloc.lower()
    return host[4:] if host.startswith("www.") else host


def is_india(c):
    # Match "India" as a whole location part; a plain substring check also matches "Indiana" / "Indianapolis".
    parts = [p.strip() for p in re.split(r"[,;]", c.get("all_locations") or "")]
    return "India" in (c.get("regions") or []) or "India" in parts


def candidates(existing_domains):
    data = requests.get(YC_DATA_URL, timeout=60).json()
    out = [
        c for c in data
        if c.get("status") == "Active" and c.get("website") and is_india(c)
        and config.MIN_TEAM_SIZE <= (c.get("team_size") or 0) <= config.MAX_TEAM_SIZE
        and domain(c["website"]) not in existing_domains
    ]
    out.sort(key=lambda c: (not c.get("isHiring"), c.get("team_size") or 999))  # hiring + smaller first
    return out


def rank(email):
    local = email.split("@")[0]
    for i, p in enumerate(TOP):
        if local.startswith(p):
            return i
    for i, p in enumerate(GENERIC):
        if local.startswith(p):
            return len(TOP) + 1 + i
    return len(TOP)


def find_email(website):
    base = (website if website.startswith("http") else "https://" + website).rstrip("/")
    dom = domain(website)
    found = set()
    for path in PAGES:
        try:
            r = requests.get(base + path, headers=HTTP_HEADERS, timeout=8)
        except requests.RequestException:
            continue
        if r.status_code != 200:
            continue
        for e in EMAIL_RE.findall(r.text):
            e = e.lower().strip(".")
            local, edom = e.split("@", 1)
            if not (edom == dom or edom.endswith("." + dom)):
                continue  # only the company's own domain
            if any(b in local for b in BLOCKED):
                continue
            found.add(e)
        if any(rank(e) < len(TOP) for e in found):
            break  # already have a founder/careers-type address
    return sorted(found, key=rank)[0] if found else ""


def role_for(email):
    local = email.split("@")[0]
    if local.startswith(("founder", "ceo")):
        return "Founders inbox"
    if any(local.startswith(p) for p in ("careers", "career", "jobs", "hiring", "hr", "talent", "recruit", "people")):
        return "Hiring inbox"
    if any(local.startswith(p) for p in GENERIC):
        return "General inbox"
    return "Team member"


def main():
    sheet = LeadSheet(config.SHEET_ID)
    existing = {domain(r["website"]) for r in sheet.rows() if r.get("website")}
    pool = candidates(existing)
    print(f"{len(pool)} Indian YC startups not yet in your sheet")

    new_rows, with_email = [], 0
    for c in pool[: config.LEAD_SCAN_LIMIT]:
        if with_email >= config.LEADS_PER_DAY:
            break
        email = find_email(c["website"])
        notes = "; ".join(x for x in [
            f"YC {c.get('batch', '')}".strip(),
            c.get("one_liner", ""),
            ", ".join(c.get("industries") or []),
            f"team ~{c.get('team_size')}" if c.get("team_size") else "",
            "listed as hiring on YC" if c.get("isHiring") else "",
        ] if x)
        new_rows.append({
            "company": c["name"],
            "website": c["website"],
            "contact_role": role_for(email) if email else "",
            "email": email,
            "notes": notes[:500],
            "status": "new" if email else "no_email",
        })
        with_email += bool(email)
        print(f"  {c['name']}: {email or 'no public email'}")

    sheet.add_rows(new_rows)
    print(f"Added {len(new_rows)} rows ({with_email} with email)")


if __name__ == "__main__":
    main()