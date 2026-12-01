# Cold Outreach Autopilot

Sends 20 personalised internship emails per weekday to Indian startup founders and HR, with your resume attached.

```
02:30 IST  draft.py    reads each new lead's website, Gemini writes a custom email into the Sheet
  you      (5 min)     review drafts in the Sheet, set status → approved (or edit / skip)
10:00 IST  send.py     checks replies & bounces, sends follow-ups + up to 10 approved emails, 2–4 min apart
13:00 IST  send.py     same, next 10
```

## Status flow (the `status` column)
`new` (or blank) → `drafted` → **you set `approved`** → `sent` → `followed_up` (after 5 days, no reply) → `replied` / `bounced`
Other values: `low_fit` (the model thinks it's a weak match; approve anyway if you disagree), `skip`, `duplicate`, `error` (see `error` column).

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
3. Set them to `approved`, then run `send` manually with `dry_run = true`; check the logs.
4. Run `send` again with `dry_run = false`. Check the email, the attachment, and how it looks on your phone.
5. Delete the test rows. The schedule now runs on its own.

## Automatic leads
Every night before drafting, `find_leads.py` takes Indian startups from the public YC company dataset (hiring ones first),
looks for a public careers/founders/hello email on their own website, and adds up to 20 as new rows.
Companies with no public email get status `no_email`: look up the founder (LinkedIn, the company site), put their
email in, and clear the status. These usually get the best replies.
The YC pool is roughly 150 Indian companies, so it runs out after a couple of weeks; after that, add leads by hand.

## Adding leads by hand
Add rows with `company`, `website`, `contact_name`, `contact_role`, `email`; leave `status` blank. The `notes` column is powerful: a line like "Building voice AI for clinics, raised seed in Oct" makes the email noticeably sharper.
Good sources: Wellfound, YC "Work at a Startup" (filter India), Cutshort, Instahyre, Inc42 / YourStory funding news. Use Apollo.io or Hunter.io free tiers to find emails, and verify them before adding. Bounces hurt your Gmail reputation.

## Safety rules built in
- Never emails the same address twice (except the one threaded follow-up).
- Stops following up as soon as anyone from that company's domain replies.
- Random gaps between sends; max 10 per slot.
- `AUTO_APPROVE` is off. Turn it on (repo variable `AUTO_APPROVE=true`) only after a couple of weeks of drafts you never needed to edit.

## Notes
- GitHub's scheduled runs can start 5–20 minutes late at busy times; that's fine here.
- Private repos get a limited number of free Actions minutes per month. This setup uses roughly 1,300–1,500, mostly waiting between sends. Lowering `MAX_GAP_SEC` reduces it.
- Week 1: set repo variable `SLOT_SIZE=5` (10/day) to warm up, then go to 10.