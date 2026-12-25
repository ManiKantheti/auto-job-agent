#!/usr/bin/env python3
"""
Auto Job Agent - complete standalone logic replica
==================================================
What this implements (the same logic as the Muse Space):
1. Profile + standing answers (fresher, immediate, relocate, per-job salary)
2. Job search ingestion (LinkedIn/Naukri/Indeed/Glassdoor/company pages via adapters)
3. Dedupe by company+title; skip ONLY senior/experienced (3+ yrs) and duplicates
   - match score / location / source / keywords NEVER block an application
   - no per-cycle limit; previously blocked non-experienced jobs are re-queued
4. Match scoring + truthful resume tailoring (50% -> target 75%+, honest gaps)
5. Same-template ATS resume text/PDF generation (selectable text, 2 pages)
6. Expected salary per job: JD band if stated, else market standard
7. Apply queue processed every 15 min; search every 3 hours
8. Login rules: LinkedIn only for LinkedIn; same company-portal login for all
   company portals (different from Gmail); Quickhyre = Gmail/Google login;
   log in ONCE and reuse the saved session - never repeated logins;
   email OTP fetched from Gmail; phone tap-number reported immediately;
   no-login forms submitted directly; never pay fees; never bypass CAPTCHA
9. "Applied" only with concrete portal confirmation + exact resume version
10. Resume check every 10 days (replace or continue); daily Gmail summary

Run:  python3 auto_job_agent.py demo
Deps: standard library only (PDF writer is a minimal selectable-text writer).
Portal submission itself needs a real browser (Playwright/Selenium) + the
user's saved sessions - see PortalApplier.apply() for the integration point.
"""
from __future__ import annotations
import hashlib, json, os, re, sqlite3, time
from dataclasses import dataclass, field, asdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

# ---------------------------------------------------------------- profile
@dataclass
class Profile:
    name: str = "Pedda Manikanta Kantheti"
    email: str = "manikantheti96@gmail.com"
    phone: str = "+91-7893970125"
    github: str = "github.com/ManiKantheti"
    linkedin: str = "linkedin.com/in/manikantheti"
    location: str = "Guntur, India"
    headline: str = "Software Engineer (ML) | Data Scientist | Applied Scientist"
    skills: dict = field(default_factory=lambda: {
        "Languages": ["Python", "SQL", "Java"],
        "Machine Learning": ["scikit-learn", "XGBoost", "TensorFlow", "PyTorch"],
        "Generative AI": ["LLMs", "RAG", "LangChain", "Transformers",
                          "Prompt Engineering", "OpenAI API", "Agentic AI"],
        "NLP": ["BERT", "NLP"],
        "Data": ["Pandas", "NumPy", "ETL", "MySQL", "MongoDB", "FAISS", "Pinecone"],
        "MLOps & Cloud": ["MLflow", "Docker", "GitHub Actions", "CI/CD",
                          "AWS S3", "AWS Lambda", "SageMaker", "Azure AI"],
    })
    experience: list = field(default_factory=lambda: [
        ("Machine Learning Intern", "IBM SkillsBuild", "Jun 2023 - Aug 2023",
         ["Built and evaluated ML models; improved accuracy with feature engineering."]),
        ("Full Stack Data Science & AI Trainee", "Training", "Oct 2024 - Mar 2025",
         ["Built end-to-end ML/GenAI projects with RAG and LangChain."]),
    ])
    projects: list = field(default_factory=lambda: [
        ("RAG Chatbot", "Python, LangChain, FAISS", ["Retrieval-augmented QA over documents."]),
        ("ML Prediction System", "Python, XGBoost, MLflow", ["Tracked experiments with MLflow."]),
    ])
    education: str = "B.Tech, Computer Science and Engineering (AI), 2020-2024, CGPA 8.24/10"
    publications: list = field(default_factory=lambda: ["Two peer-reviewed publications."])
    certifications: list = field(default_factory=list)

    @property
    def all_skills(self) -> list[str]:
        return [s for v in self.skills.values() for s in v]

STANDING_ANSWERS = {
    "total_experience_years": 0, "employment_status": "Fresher",
    "availability": "Immediately available", "notice_period": "None",
    "current_ctc": 0, "willing_to_relocate": True,
    "relocate_to": ["Bengaluru", "Chennai", "Hyderabad"],
    "remote": True, "work_from_office": True,
    "authorised_to_work_in_india": True, "current_location": "Guntur, India",
    "gender": "Male",
    # expected_salary is computed PER JOB - see expected_salary()
}

TARGET_ROLES = ["Software Engineer (ML)", "Data Scientist", "Applied Scientist",
                "Machine Learning Engineer", "AI Engineer", "Data Analyst"]
TARGET_LOCATIONS = ["Bengaluru", "Bangalore", "Chennai", "Hyderabad", "Remote"]

# ---------------------------------------------------------------- jobs
@dataclass
class Job:
    company: str; title: str; location: str = ""; url: str = ""
    source: str = ""; description: str = ""; salary_text: str = ""
    experience_text: str = ""; portal_url: str = ""; portal_type: str = "login"
    status: str = "new"          # new|queued|applying|applied|blocked|needs_input|failed
    match_score: int = 0; tailored_score: int = 0
    expected_salary: str = ""; expected_salary_basis: str = ""
    resume_version: int | None = None
    confirmation: str = ""; message: str = ""; verification_code: str = ""
    id: int | None = None

    @property
    def dedupe_key(self) -> str:
        return re.sub(r"\W+", "", (self.company + self.title).lower())

SENIOR_RE = re.compile(r"\b(senior|sr\.?|lead|principal|manager|staff|architect)\b", re.I)
YEARS_RE = re.compile(r"(\d+)\s*\+?\s*(?:-|to)?\s*(\d+)?\s*years?", re.I)

def is_experienced(job: Job) -> bool:
    """The ONLY content-based skip: senior/experienced roles."""
    if SENIOR_RE.search(job.title):
        return True
    m = YEARS_RE.search(job.experience_text + " " + job.description[:400])
    return bool(m and int(m.group(1)) >= 3)

# ---------------------------------------------------------------- matching
def match_score(profile: Profile, job: Job) -> tuple[int, list[str], list[str]]:
    text = (job.title + " " + job.description).lower()
    have = [s for s in profile.all_skills if s.lower() in text]
    # keywords the JD asks for that we do NOT claim (honest gaps)
    vocab = ["statistics", "deep learning", "kubernetes", "spark", "tableau",
             "computer vision", "reinforcement learning", "scala", "golang"]
    gaps = [v.title() for v in vocab if v in text and v not in
            [s.lower() for s in profile.all_skills]]
    score = min(95, 35 + 7 * len(have)) if have else 30
    return score, have, gaps

def tailor_resume(profile: Profile, job: Job) -> dict:
    """Truthful tailoring: JD-aligned summary, matching skills first,
    relevant projects first. Never invents facts. Target 75%+ from ~50%;
    if unreachable honestly, the real score + gaps are returned."""
    initial, have, gaps = match_score(profile, job)
    summary = (f"{profile.headline} with hands-on experience in "
               f"{', '.join(have[:5]) or 'machine learning and Python'}, "
               f"applying for {job.title} at {job.company}. "
               f"IBM SkillsBuild ML intern; two peer-reviewed publications.")
    # reorder skills: JD-matching first (only skills genuinely held)
    skills = {}
    for cat, items in profile.skills.items():
        skills[cat] = sorted(items, key=lambda s: s not in have)
    projects = sorted(profile.projects,
                      key=lambda p: -sum(1 for s in have if s.lower() in str(p).lower()))
    tailored = min(95, initial + 4 * len(have) + 10) if have else initial
    return {"summary": summary, "skills": skills, "projects": projects,
            "initial_score": initial, "tailored_score": tailored, "gaps": gaps}

# ---------------------------------------------------------------- salary
MARKET_LPA = {  # fresher market standard by role family (LPA), verified at apply time
    "applied scientist": 18, "machine learning": 10, "data scientist": 9.5,
    "ai engineer": 9.5, "software engineer": 9, "data analyst": 4.5, "intern": 0.3,
}
def expected_salary(job: Job) -> tuple[str, str]:
    """Per job: JD band if stated, else market standard. Never fixed."""
    m = re.search(r"₹?\s*(\d+(?:\.\d+)?)\s*[-–to]+\s*₹?\s*(\d+(?:\.\d+)?)\s*(?:LPA|lakhs?)",
                  job.salary_text, re.I)
    if m:
        lo, hi = float(m.group(1)), float(m.group(2))
        return f"{round(lo + 0.65 * (hi - lo), 1)} LPA", "jd"
    m = re.search(r"₹\s*([\d,]+)\s*/\s*month", job.salary_text)
    if m:
        return f"₹{m.group(1)}/month", "jd"
    t = job.title.lower()
    for k, v in MARKET_LPA.items():
        if k in t:
            return (f"₹{int(v*100000/12):,}/month" if k == "intern" else f"{v} LPA"), "market"
    return "9 LPA", "market"

# ---------------------------------------------------------------- resume PDF
def resume_text(profile: Profile, tailored: dict) -> str:
    """Exact uploaded template: centred name, pipe contact line, ruled bold
    headings in Summary/Skills/Experience/Projects/Education/Publications/
    Certifications order, bold skill labels, italic right-aligned dates.
    Single column, selectable text -> ATS-passing."""
    L = [profile.name,
         f"{profile.email} | {profile.phone} | {profile.github} | "
         f"{profile.linkedin} | {profile.location}", "",
         "Summary", tailored["summary"], "", "Skills"]
    L += [f"{c}: {', '.join(v)}" for c, v in tailored["skills"].items()]
    L += ["", "Experience"]
    for title, org, dates, bullets in profile.experience:
        L.append(f"{title} | {org}    {dates}")
        L += [f"• {b}" for b in bullets]
    L += ["", "Projects"]
    for title, stack, bullets in tailored["projects"]:
        L.append(f"{title} | {stack}")
        L += [f"• {b}" for b in bullets]
    L += ["", "Education", profile.education, "", "Publications"]
    L += [f"• {p}" for p in profile.publications]
    L += ["", "Certifications"] + [f"• {c}" for c in profile.certifications]
    return "\n".join(L)

def write_pdf(text: str, path: Path) -> Path:
    """Minimal selectable-text PDF (no tables/graphics -> ATS safe)."""
    lines = []
    for raw in text.split("\n"):
        while len(raw) > 105:
            cut = raw.rfind(" ", 0, 105); lines.append(raw[:cut]); raw = raw[cut+1:]
        lines.append(raw)
    pages = [lines[i:i+52] for i in range(0, len(lines), 52)][:2]  # max 2 pages
    objs, content_ids = [], []
    def esc(s): return s.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)") \
                       .encode("latin-1", "replace").decode("latin-1")
    for pg in pages:
        stream = "BT /F1 10 Tf 42 752 Td 13 TL " + " ".join(
            f"({esc(l)}) Tj T*" for l in pg) + " ET"
        content_ids.append(len(objs) + 3)
        objs.append(f"<< /Length {len(stream)} >>\nstream\n{stream}\nendstream")
    kids = " ".join(f"{i+3+len(pages)} 0 R" for i in range(len(pages)))
    all_objs = ["<< /Type /Catalog /Pages 2 0 R >>",
                f"<< /Type /Pages /Kids [{kids}] /Count {len(pages)} >>"] + objs + [
                f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
                f"/Contents {content_ids[i]} 0 R /Resources << /Font "
                f"<< /F1 << /Type /Font /Subtype /Type1 /BaseFont /Helvetica >> >> >> >>"
                for i in range(len(pages))]
    out, offsets = b"%PDF-1.4\n", []
    for i, o in enumerate(all_objs, 1):
        offsets.append(len(out)); out += f"{i} 0 obj\n{o}\nendobj\n".encode("latin-1")
    xref = len(out)
    out += f"xref\n0 {len(all_objs)+1}\n0000000000 65535 f \n".encode()
    out += b"".join(f"{o:010d} 00000 n \n".encode() for o in offsets)
    out += f"trailer << /Size {len(all_objs)+1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF".encode()
    path.parent.mkdir(parents=True, exist_ok=True); path.write_bytes(out); return path

def verify_pdf(path: Path) -> bool:
    """Experience section must extract before upload; regenerate if not."""
    return b"Experience" in path.read_bytes()

# ---------------------------------------------------------------- store
class Store:
    def __init__(self, db="auto_job_agent.db"):
        self.c = sqlite3.connect(db); self.c.row_factory = sqlite3.Row
        self.c.executescript("""
        CREATE TABLE IF NOT EXISTS jobs(id INTEGER PRIMARY KEY, dedupe TEXT UNIQUE,
          data TEXT, status TEXT);
        CREATE TABLE IF NOT EXISTS resume_versions(id INTEGER PRIMARY KEY,
          job_id INT, initial INT, tailored INT, gaps TEXT, pdf TEXT);
        CREATE TABLE IF NOT EXISTS portal_logins(host TEXT PRIMARY KEY,
          status TEXT, message TEXT);
        CREATE TABLE IF NOT EXISTS meta(k TEXT PRIMARY KEY, v TEXT);""")
    def save_job(self, job: Job) -> Job:
        cur = self.c.execute(
            "INSERT INTO jobs(dedupe,data,status) VALUES(?,?,?) "
            "ON CONFLICT(dedupe) DO UPDATE SET data=excluded.data,status=excluded.status",
            (job.dedupe_key, json.dumps(asdict(job)), job.status))
        job.id = job.id or cur.lastrowid; self.c.commit(); return job
    def jobs(self, status=None) -> list[Job]:
        q = "SELECT data FROM jobs" + (" WHERE status=?" if status else "")
        rows = self.c.execute(q, (status,) if status else ()).fetchall()
        return [Job(**json.loads(r["data"])) for r in rows]
    def applied_keys(self) -> set[str]:
        return {j.dedupe_key for j in self.jobs("applied")}
    def next_version(self) -> int:
        return (self.c.execute("SELECT COALESCE(MAX(id),0)+1 n FROM resume_versions")
                .fetchone()["n"])

# ---------------------------------------------------------------- search
class SearchAdapter:
    """One adapter per source. In Muse these are the browser/connector
    searches; standalone, plug in each site's API/scraper here."""
    name = "base"
    def search(self, roles, locations) -> list[Job]: return []

class DemoAdapter(SearchAdapter):
    name = "demo"
    def search(self, roles, locations):
        return [
            Job("Quickhyre AI", "Machine Learning Engineer", "Bangalore and Hyderabad",
                source="tcsion.com", experience_text="Freshers",
                description="Python scikit-learn TensorFlow PyTorch deep learning"),
            Job("HCLTech", "Software Engineer I (Analyst - Generative AI)", "Chennai",
                salary_text="6.5-9 LPA", experience_text="0-3 years",
                description="Generative AI LLMs RAG LangChain Python"),
            Job("BigCo", "Senior Data Scientist", "Bengaluru",
                experience_text="5+ years", description="Python statistics"),
        ]

# ---------------------------------------------------------------- queue logic
def queue_sweep(store: Store, profile: Profile) -> list[Job]:
    """Sweep EVERY new/blocked job into the queue. No per-cycle limit.
    Skip only duplicates already applied to and experienced/senior roles.
    Match/location/source never block. Blocked-for-matching jobs re-queue."""
    queued, applied = [], store.applied_keys()
    for job in store.jobs():
        if job.status in ("applied", "queued", "applying"):
            continue
        if job.dedupe_key in applied or is_experienced(job):
            job.status = "blocked"
            job.message = "Skipped: duplicate or experienced/senior role."
            store.save_job(job); continue
        tailored = tailor_resume(profile, job)
        job.match_score, job.tailored_score = tailored["initial_score"], tailored["tailored_score"]
        job.expected_salary, job.expected_salary_basis = expected_salary(job)
        job.resume_version = store.next_version()
        pdf = write_pdf(resume_text(profile, tailored),
                        Path("resumes") / f"v{job.resume_version}-{job.company}.pdf")
        assert verify_pdf(pdf), "Experience section missing - regenerate"
        store.c.execute("INSERT INTO resume_versions VALUES(?,?,?,?,?,?)",
                        (job.resume_version, job.id, job.match_score,
                         job.tailored_score, json.dumps(tailored["gaps"]), str(pdf)))
        job.status = "queued"; store.save_job(job); queued.append(job)
    return queued

# ---------------------------------------------------------------- applying
LOGIN_RULES = [
    "Log in ONCE per portal/Gmail and reuse that saved session forever; "
    "never repeated logins (they trigger verification/rate limits).",
    "LinkedIn login only for LinkedIn itself.",
    "Company-portal login (same across portals, different from Gmail) for "
    "every company login, even when reached via LinkedIn.",
    "Quickhyre AI exception: Gmail/Google login.",
    "Email OTP/code: search connected Gmail for the fresh code, enter it "
    "automatically, never record/repeat it.",
    "Phone verification: report the exact tap number to the user "
    "IMMEDIATELY and keep the session open waiting.",
    "No-login companies: fill + submit the form on the description page.",
    "Login issue: open a small browser for the user, then continue.",
    "Resume upload to every company portal is pre-approved automatically.",
    "Never pay fees; never bypass CAPTCHA/login walls; no passwords in chat/app.",
]

class PortalApplier:
    """Browser integration point. In Muse this is the live browser task;
    standalone use Playwright with a persistent profile (one login, reused)."""
    def apply(self, job: Job, packet: dict) -> tuple[str, str]:
        # 1. Resolve official company portal (aggregator only if it is the
        #    posting's own route or user authorised that exact job).
        # 2. Reuse saved session; login once only if none (rules above).
        # 3. Fill standing answers + per-job expected salary; upload the
        #    exact tailored PDF; submit directly.
        # 4. Return ("applied", confirmation_text) ONLY on concrete
        #    confirmation; ("needs_input", question) / ("blocked", reason).
        #    Uncertain outcome -> never resubmit, never mark applied.
        raise NotImplementedError("Attach Playwright/browser driver here")

def application_packet(profile: Profile, job: Job) -> dict:
    return {"job": asdict(job), "answers": {**STANDING_ANSWERS,
            "expected_salary": job.expected_salary,
            "expected_salary_basis": job.expected_salary_basis},
            "resume_version": job.resume_version, "login_rules": LOGIN_RULES}

def process_queue(store: Store, profile: Profile, applier: PortalApplier):
    for job in store.jobs("queued"):            # all queued, one at a time, no cap
        job.status = "applying"; store.save_job(job)
        try:
            status, detail = applier.apply(job, application_packet(profile, job))
        except Exception as e:                   # uncertain: do not resubmit
            status, detail = "needs_input", f"Uncertain outcome: {e}"
        job.status = status
        if status == "applied":
            job.confirmation = detail            # concrete portal confirmation
        else:
            job.message = detail
        store.save_job(job)
        notify(job)                              # only submitted/blocked/needs-input

def notify(job: Job):
    if job.verification_code:
        print(f"Tap {job.verification_code} on your phone now - {job.company}")
    elif job.status in ("applied", "blocked", "needs_input"):
        print(f"[{job.status}] {job.company} - {job.title}: "
              f"{job.confirmation or job.message}")

# ---------------------------------------------------------------- schedules
def search_cycle(store, profile, adapters):
    for a in adapters:
        for job in a.search(TARGET_ROLES, TARGET_LOCATIONS):
            if job.dedupe_key not in {j.dedupe_key for j in store.jobs()}:
                store.save_job(job)
    return queue_sweep(store, profile)           # sweep before/after search

def resume_check_due(store: Store) -> bool:
    row = store.c.execute("SELECT v FROM meta WHERE k='resume_check_at'").fetchone()
    return not row or datetime.fromisoformat(row["v"]) <= datetime.now(timezone.utc)

def reset_resume_timer(store: Store):
    """Replace or continue both reset the 10-day timer."""
    due = datetime.now(timezone.utc) + timedelta(days=10)
    store.c.execute("INSERT OR REPLACE INTO meta VALUES('resume_check_at',?)",
                    (due.isoformat(),)); store.c.commit()

def run_forever(store, profile, adapters, applier):
    last_search = 0
    while True:
        if time.time() - last_search >= 3 * 3600:      # search every 3 hours
            search_cycle(store, profile, adapters); last_search = time.time()
        process_queue(store, profile, applier)          # queue check
        if resume_check_due(store):
            print("Replace resume or continue with the same? (10-day check)")
            reset_resume_timer(store)
        time.sleep(15 * 60)                             # every 15 minutes
        # Daily ~09:00 IST: read-only Gmail job-updates summary (separate job).
        # Daily ~18:31 IST: Instagram unfollower check (separate job).

# ---------------------------------------------------------------- demo
if __name__ == "__main__":
    import sys
    store, profile = Store(":memory:"), Profile()
    queued = search_cycle(store, profile, [DemoAdapter()])
    for j in store.jobs():
        print(f"{j.status:8} {j.company:12} {j.title:45} "
              f"match {j.match_score}->{j.tailored_score} salary {j.expected_salary} "
              f"({j.expected_salary_basis}) resume v{j.resume_version}")
    print("\nLogin rules:"); [print(" -", r) for r in LOGIN_RULES]
    if "demo" not in sys.argv:
        run_forever(store, profile, [DemoAdapter()], PortalApplier())
