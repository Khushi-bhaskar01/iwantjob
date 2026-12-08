"""Edit this file to change who you are, what you're asking for, and how aggressive the sending is."""
import os


def _flag(name, default="false"):
    return os.environ.get(name, default).strip().lower() in ("1", "true", "yes")


# --- You -------------------------------------------------------------------
SENDER_NAME = "Khushi Bhaskar"
SENDER_EMAIL = os.environ.get("GMAIL_ADDRESS", "khushibhaskar.2006@gmail.com")
GMAIL_APP_PASSWORD = os.environ.get("GMAIL_APP_PASSWORD", "")
LINKEDIN_URL = "https://www.linkedin.com/in/khushi-bhaskar-b00586324/"   # <-- fill in
GITHUB_URL = "https://github.com/Khushi-bhaskar01"               # <-- fill in

RESUME_PATH = "resume.pdf"
RESUME_ATTACHMENT_NAME = "Khushi_Bhaskar_Resume.pdf"

# --- What you're asking for -------------------------------------------------
TARGET_ROLE = "Software Developer Intern (Backend / Full Stack)"
AVAILABILITY = "Remote, or on-site in Delhi NCR; can start immediately"

SIGNATURE = f"""Best,
{SENDER_NAME}
B.Tech CSE (AI), USICT (GGSIPU)
LinkedIn: {LINKEDIN_URL}
GitHub: {GITHUB_URL}"""

FOLLOWUP_TEMPLATE = """Hi {name},

Just bringing this back to the top of your inbox. I'd still love to contribute to {company} as a backend / full-stack intern. Happy to do a quick 10-minute call or a short take-home task, whichever is easier for you.

Thanks!"""

# --- Services ---------------------------------------------------------------
SHEET_ID = os.environ.get("SHEET_ID", "")
LLM_PROVIDER = os.environ.get("LLM_PROVIDER", "gemini")   # "gemini" (free tier) or "anthropic"
GEMINI_MODEL = os.environ.get("GEMINI_MODEL", "gemini-2.5-flash")  # check aistudio.google.com for current free models
ANTHROPIC_MODEL = os.environ.get("ANTHROPIC_MODEL", "claude-sonnet-5-5")

# --- Volume & timing ----------------------------------------------------------
SLOT_SIZE = int(os.environ.get("SLOT_SIZE", "10"))        # emails per slot (2 slots/day)
DRAFT_LIMIT = int(os.environ.get("DRAFT_LIMIT", "25"))    # drafts written per night
MIN_GAP_SEC = int(os.environ.get("MIN_GAP_SEC", "120"))   # random gap between sends
MAX_GAP_SEC = int(os.environ.get("MAX_GAP_SEC", "240"))
FOLLOWUP_AFTER_DAYS = 5
MAX_FOLLOWUPS_PER_SLOT = int(os.environ.get("MAX_FOLLOWUPS_PER_SLOT", "3"))
# Scheduled sends only go out between these hours (IST, Mon-Fri). A late GitHub run outside it does nothing.
SEND_WINDOW_START = int(os.environ.get("SEND_WINDOW_START", "9"))
SEND_WINDOW_END = int(os.environ.get("SEND_WINDOW_END", "15"))
MIN_FIT_SCORE = 5            # drafts scored below this are parked as "low_fit"

# --- Automatic lead finding (find_leads.py) ------------------------------------
LEADS_PER_DAY = int(os.environ.get("LEADS_PER_DAY", "20"))
LEAD_SCAN_LIMIT = int(os.environ.get("LEAD_SCAN_LIMIT", "50"))
MIN_TEAM_SIZE, MAX_TEAM_SIZE = 2, 300
RESCAN_PER_DAY = int(os.environ.get("RESCAN_PER_DAY", "20"))   # old "no_email" rows re-checked per night
USE_YC_FOUNDERS = True        # read founder names from each company's YC page
GUESS_FOUNDER_EMAILS = True   # no public email -> guess firstname@domain (marked "Founder (guessed email)")
# --- Safety switches ------------------------------------------------------------
AUTO_APPROVE = _flag("AUTO_APPROVE")   # true = skip your review step (not recommended)
DRY_RUN = _flag("DRY_RUN")             # true = print instead of sending, no sheet writes

FREE_MAIL_DOMAINS = {"gmail.com", "yahoo.com", "outlook.com", "hotmail.com", "icloud.com", "proton.me", "rediffmail.com"}
