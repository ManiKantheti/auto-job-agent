# Auto Job Agent — full logic

The Muse Space itself is a hosted full-stack app whose source cannot be
exported as one file, so `auto_job_agent.py` is a complete standalone
replica of its logic (tested: `python3 auto_job_agent.py demo`).

## Flow
1. **Search every 3 hours** — LinkedIn, Naukri, Indeed, Glassdoor, company
   career pages. Focus: Bengaluru, Chennai, Hyderabad, remote; Software
   Engineer (ML), Data Scientist, Applied Scientist + close entry-level roles.
2. **Queue sweep, no limit** — every job found is queued. Skip ONLY
   duplicates (company+title already applied) and experienced/senior roles
   (senior/lead/manager/principal or clearly 3+ years). Match score,
   keywords, title, location and source NEVER block. Previously blocked
   non-experienced jobs are re-queued. Never pay any fee.
3. **Resume tailoring per job** — same template as the uploaded resume
   (centred name, pipe contact line, Summary/Skills/Experience/Projects/
   Education/Publications/Certifications, ruled headings, 2 pages,
   selectable ATS text). ~50% match is tailored truthfully toward 75%+
   (JD-aligned summary, genuine matching skills first, relevant projects
   first); never invent facts; honest score + gaps shown.
4. **Expected salary per job** — JD band if stated, else market standard
   for role/company/location. Changes every job, never fixed.
5. **Standing answers** — fresher/0 years, immediately available, current
   CTC 0, relocate yes, remote/WFO yes, authorised to work in India,
   Guntur, Male.
6. **Apply directly on the company portal** (queue checked every 15 min,
   all queued, one at a time). Aggregator only if it is the posting's own
   route or authorised for that exact job. Resume upload pre-approved.
7. **Logins** — log in ONCE, reuse the saved session forever, never
   repeated logins. LinkedIn login only for LinkedIn; same company-portal
   login for every company portal (different from Gmail); Quickhyre =
   Gmail/Google login. Email OTP fetched from Gmail automatically. Phone
   verification tap-number sent to Pedda immediately. No-login forms
   submitted directly. Login issue → small browser for Pedda, then continue.
8. **Applied only with concrete portal confirmation** + exact resume
   version recorded. Uncertain outcome → never resubmit.
9. **Every 10 days** — ask replace resume or continue with same.
10. **Daily ~09:00 IST** Gmail job-updates summary; notify only on
    submitted / blocked / login-or-input-needed; notify after app updates.

## Run
```bash
python3 auto_job_agent.py demo   # demo with sample jobs
python3 auto_job_agent.py        # scheduler loop (needs a browser driver
                                 # in PortalApplier.apply for real portals)
```
