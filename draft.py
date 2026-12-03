"""Nightly job: for each new lead, read the company's website and draft a personalised email into the sheet."""
import json
import re
import time

import os

import requests
from bs4 import BeautifulSoup
from pypdf import PdfReader

import config
from prompts import SYSTEM_PROMPT, build_user_prompt
from sheet import LeadSheet

HTTP_HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; personal-job-outreach/1.0)"}


def resume_text():
    return "\n".join(page.extract_text() or "" for page in PdfReader(config.RESUME_PATH).pages)


def page_text(url):
    try:
        r = requests.get(url, headers=HTTP_HEADERS, timeout=15)
        if r.status_code != 200 or "text/html" not in r.headers.get("content-type", ""):
            return ""
    except requests.RequestException:
        return ""
    soup = BeautifulSoup(r.text, "html.parser")
    for tag in soup(["script", "style", "noscript", "svg"]):
        tag.decompose()
    title = soup.title.get_text(strip=True) if soup.title else ""
    text = re.sub(r"\s+", " ", soup.get_text(" ", strip=True))
    return f"{title} | {text}"[:3500]


def company_text(website):
    if not website:
        return ""
    base = (website if website.startswith("http") else "https://" + website).rstrip("/")
    seen, parts = set(), []
    for path in ("", "/about", "/careers"):
        text = page_text(base + path)
        if text and text not in seen:
            seen.add(text)
            parts.append(f"[{path or '/'}] {text}")
    return "\n\n".join(parts)[:8000]


def call_gemini(system, user):
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{config.GEMINI_MODEL}:generateContent"
    body = {
        "systemInstruction": {"parts": [{"text": system}]},
        "contents": [{"role": "user", "parts": [{"text": user}]}],
        "generationConfig": {"responseMimeType": "application/json", "maxOutputTokens": 8192},
    }
    for attempt in range(4):
        try:
            r = requests.post(url, json=body, timeout=90,
                              headers={"x-goog-api-key": os.environ["GEMINI_API_KEY"]})
        except requests.RequestException as e:
            err = f"Gemini network error: {e}"
        else:
            if r.status_code == 200:
                break
            err = f"Gemini {r.status_code}: {r.text[:200]}"
            if r.status_code not in (429, 500, 502, 503, 504):
                raise RuntimeError(err)
        time.sleep(20 * (attempt + 1))  # rate limit / overload: back off and retry
    else:
        raise RuntimeError(err)
    cands = r.json().get("candidates") or []
    parts = (cands[0].get("content") or {}).get("parts") if cands else None
    if not parts:
        reason = cands[0].get("finishReason") if cands else r.json().get("promptFeedback", {}).get("blockReason")
        raise RuntimeError(f"Gemini returned no text (reason: {reason})")
    return "".join(p.get("text", "") for p in parts)


def call_anthropic(system, user):
    import anthropic  # only needed if you switch providers
    msg = anthropic.Anthropic().messages.create(
        model=config.ANTHROPIC_MODEL, max_tokens=1000, system=system,
        messages=[{"role": "user", "content": user}],
    )
    return "".join(b.text for b in msg.content if b.type == "text")


def draft_email(resume, lead, site):
    call = call_anthropic if config.LLM_PROVIDER == "anthropic" else call_gemini
    text = call(SYSTEM_PROMPT, build_user_prompt(resume, lead, site))
    match = re.search(r"\{.*\}", text, re.S)
    if not match:
        raise ValueError(f"Model did not return JSON: {text[:200]}")
    return json.loads(match.group(0))


MAX_TRIES = 3
TRY_RE = re.compile(r"^\[try (\d+)\]")


def tries(lead):
    m = TRY_RE.match(lead.get("error", ""))
    return int(m.group(1)) if m else 0


def main():
    sheet = LeadSheet(config.SHEET_ID)
    resume = resume_text()

    # New leads, plus failed drafts retried on later nights (up to MAX_TRIES).
    todo = [r for r in sheet.rows()
            if r.get("email") and r.get("company")
            and (r["status"] in ("", "new") or (r["status"] == "error" and tries(r) < MAX_TRIES))]
    todo = todo[: config.DRAFT_LIMIT]
    print(f"Drafting {len(todo)} emails")

    for lead in todo:
        try:
            site = company_text(lead.get("website", ""))
            d = draft_email(resume, lead, site)
            score = int(d.get("fit_score", 0))
            if score < config.MIN_FIT_SCORE:
                status = "low_fit"
            else:
                status = "approved" if config.AUTO_APPROVE else "drafted"
            sheet.update(
                lead,
                subject=d["subject"].strip(),
                body=d["body"].strip(),
                fit_score=score,
                fit_reason=d.get("fit_reason", ""),
                status=status,
                error="",
            )
            print(f"  {lead['company']}: {status} (fit {score})")
        except Exception as e:  # keep going; the error lands in the sheet
            try:
                sheet.update(lead, status="error", error=f"[try {tries(lead) + 1}] {e}"[:300])
            except Exception as e2:
                print(f"  could not record error: {e2}")
            print(f"  {lead['company']}: ERROR {e}")
        time.sleep(5)  # stay well under free-tier rate limits


if __name__ == "__main__":
    main()
