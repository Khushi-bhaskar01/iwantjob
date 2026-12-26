# Cold Outreach Autopilot

Sends 20 personalised internship emails per weekday to Indian startup founders and HR, with your resume attached.

```
night      draft       imports the Inbox tab, finds new leads, Gemini drafts a custom email per lead into the Sheet
  you      (5 min)     review drafts in the Sheet, set status → approved (or edit / skip)
morning    send        checks replies & bounces, sends follow-ups + up to 10 approved emails, 2–4 min apart
lunch      send        same, next 10
```
The workflows have no GitHub schedule (GitHub's own cron fired hours late and sent emails at night).
They are started on time by cron-job.org through the GitHub API (`workflow_dispatch`); `send` takes the inputs
`slot` (`morning` / `lunch`) and `dry_run` (default `false`).

## Status flow (the `status` column)
`new` (or blank) → `drafted` → **you set `approved`** → `sent` → `followed_up` (after 5 days, no reply) → `replied` / `bounced`
Other values: `low_fit` (the model thinks it's a weak match; approve anyway if you disagree), `skip`, `duplicate`, `error` (see `error` column; failed drafts are retried automatically for up to 3 nights).
`sending` / `sending_followup`: the email went out (or was about to) but the Sheet couldn't be updated. These are **never retried automatically**, so you can't double-send. Check your Gmail Sent folder and set the status to `sent` / `followed_up` (or back to `approved` if it never went).

## One-time setup (~30 min)

1. **Private GitHub repo.** Push this folder to a **private** repo (it contains your resume).
2. **Edit `config.py`.** Fill in your LinkedIn and GitHub URLs, and adjust `TARGET_ROLE` / `AVAILABILITY`.
3. **Gmail app password.** Turn on 2-Step Verification on your Google account, then create an App Password (Google Account → Security → App passwords). This is the `GMAIL_APP_PASSWORD`.
4. **Google Sheet.**
   - Create a sheet and paste the header row from `leads_template.csv` into row 1 (or import the CSV).
   - In Google Cloud Console: create a project, enable the **Google Sheets API**, create a **service account**, and download its JSON key.
   - Share the sheet (Editor) with the service account's email (`...@...iam.gserviceaccount.com`).
   - `SHEET_ID` is the long ID in the sheet URL between `/d/` and `/edit`.
5. **Gemini API key (free)** from aistudio.google.com → Get API key. No card needed. (Optional: to use Claude instead, add `ANTHROPIC_API_KEY`, set repo variable `LLM_PROVIDER=anthropic`, and add `anthropic` to requirements.txt.)
6. **GitHub Secrets** (repo → Settings → Secrets and variables → Actions): `GMAIL_ADDRESS`, `GMAIL_APP_PASSWORD`, `GEMINI_API_KEY`, `SHEET_ID`, `GOOGLE_SERVICE_ACCOUNT_JSON` (paste the whole JSON file).

## Test before going live
1. Add 2–3 leads where **the email is your own address** (or a friend's).
2. Actions tab → `draft` → Run workflow. Check the drafts in the Sheet.
3. Set them to `approved`, then run `send` manually with `dry_run = true` (the default is `false`!); check the logs.
4. Run `send` again with `dry_run = false`. Check the email, the attachment, and how it looks on your phone.
5. Delete the test rows. From now on cron-job.org starts the runs.

## Automatic leads
Every night before drafting, `find_leads.py` takes Indian startups from the public YC company dataset (hiring ones first),
looks for a public careers/founders/hello email on their own website, and adds up to 20 as new rows.
It also reads founder names from each company's YC page, decodes hidden emails (Cloudflare, "name [at] company [dot] com"),
and if nothing public exists guesses `firstname@company-domain`; those rows say **Founder (guessed email)** in `contact_role`.
Guesses can bounce, and bounces hurt your Gmail reputation, so approve them mainly for strong-fit companies
(set `GUESS_FOUNDER_EMAILS = False` in `config.py` if bounces climb). Old `no_email` rows are re-checked 20 a night.
Companies with nothing found get status `no_email_checked`: look up the founder (LinkedIn, the company site), put their
email in, and clear the status. These usually get the best replies.
The YC pool is roughly 150 Indian companies, and each night scans up to 50 of them, so it runs out within about a week; after that, add leads by hand.

## Adding leads by hand
Add rows with `company`, `website`, `contact_name`, `contact_role`, `email`; leave `status` blank. The `notes` column is powerful: a line like "Building voice AI for clinics, raised seed in Oct" makes the email noticeably sharper.
Good sources: Wellfound, YC "Work at a Startup" (filter India), Cutshort, Instahyre, Inc42 / YourStory funding news. Use Apollo.io or Hunter.io free tiers to find emails, and verify them before adding. Bounces hurt your Gmail reputation.

## Adding leads from job boards (the Inbox tab)
The Sheet has a second tab, **Inbox** (created automatically on the first `draft` run), with the columns
`company, website, email, role, job_link, source, notes, status`. Paste rows by hand from Wellfound, HireDoor,
Cutshort, LinkedIn etc. and leave `status` empty. Every `draft` run, `import_inbox.py`:
- turns `website` into a bare domain (or uses the email's domain if it's a company address, not Gmail etc.),
- marks the row `duplicate` if that domain or email is already in Sheet1,
- if `email` is empty, looks for a public one on the **company's own website only**. It never guesses emails and
  never opens `job_link` or any job-board page (their terms forbid scraping),
- marks it `no_mail_server` if the email's domain can't receive mail,
- otherwise adds it to Sheet1 (status `new`, or `no_email_checked` if no email was found) and marks it `imported`.

The role, source and job link go into Sheet1's `notes` as `Source: …; Role: …; Job: …`. When a `Role:` is there,
the draft applies for that exact role (e.g. "AI Engineer Intern") instead of the default `TARGET_ROLE`.
Other Inbox statuses: `bad_email`, `missing_company`. Clear the status to make a row be processed again.

## Safety rules built in
- Never emails the same address twice (except the one threaded follow-up).
- Stops following up as soon as anyone replies in the email thread (even from a personal Gmail) or anyone from the company's domain writes to you. Archived replies count too.
- Every Sheet write re-checks the row by email first, so sorting or inserting rows during a run won't mark the wrong lead. Still, avoid deleting rows between 10:00 and 14:00 IST.
- Random gaps between sends; max 10 per slot.
- `AUTO_APPROVE` is off. Turn it on (repo variable `AUTO_APPROVE=true`) only after a couple of weeks of drafts you never needed to edit.

## Notes
- Private repos get a limited number of free Actions minutes per month. This setup uses roughly 1,300–1,500, mostly waiting between sends. Lowering `MAX_GAP_SEC` reduces it.
- Week 1: set repo variable `SLOT_SIZE=5` (10/day) to warm up, then go to 10.
## Dashboard (website)
`dashboard/` is a small password-protected site: what needs your attention, emails sent per day, reply rate, pipeline, and every lead with its draft.
Preview it with fake data: `cd dashboard && python3 -m http.server` → open `http://localhost:8000/?demo`.

Deploy on Vercel (free):
1. vercel.com → sign in with GitHub → **Add New → Project** → import this repo.
2. **Root Directory: `dashboard`** (important: this way your resume and `config.py` are never served). Framework preset: Other.
3. Environment Variables: `SHEET_ID`, `GOOGLE_SERVICE_ACCOUNT_JSON` (same values as the GitHub secrets) and `DASHBOARD_PASSWORD` (a long random password, e.g. `openssl rand -base64 18`).
4. Deploy, open the URL, and enter the password. It reads the Sheet live every time you load or refresh it.
The page itself is public but holds no data; everything comes from `/api/data`, which checks the password. Don't share the password, and rotate it in Vercel if it leaks.
