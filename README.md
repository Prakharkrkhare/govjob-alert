# GovJob Alert

**Live:** [Frontend (dashboard)](https://govjob-alert.vercel.app) · [Backend (API)](https://govjob-alert.onrender.com) · [API docs](https://govjob-alert.onrender.com/docs) · [Health](https://govjob-alert.onrender.com/health)

| | URL |
|---|---|
| **Frontend** – dashboard (Vercel) | https://govjob-alert.vercel.app |
| **Backend** – API (Render) | https://govjob-alert.onrender.com |
| Backend API docs (Swagger) | https://govjob-alert.onrender.com/docs |
| Hourly job (GitHub Actions) | https://github.com/Prakharkrkhare/govjob-alert/actions/workflows/checks.yml |
| Source code | https://github.com/Prakharkrkhare/govjob-alert |

The API runs on Render's free plan and sleeps after 15 minutes idle, so the first dashboard load can take about a minute.

Watches Indian government recruitment pages, PDFs and YouTube channels, extracts every notice with an LLM,
alerts you by email / Telegram, and — once you apply — researches the exam and builds a day-by-day study plan
with free resources and daily reminders.

```
sources (web / PDF / YouTube) ─► fetch ─► LLM extraction ─► dedup ─► Postgres ─► email + Telegram alerts
                                                                        │
                    "I applied" on a notice ─► research job ─► syllabus + verified resources + study plan
                                                                        │
                                              hourly cron ─► jobs, re-plans on exam-date change, daily reminder
```

## Features

| Stage | What it does |
|---|---|
| 1 | FastAPI + Postgres, password login (JWT), sources CRUD, bulk import |
| 2 | Fetcher (httpx → Playwright fallback, PDFs via pdfplumber), Gemini / Groq extraction with grounding (links and excerpts must exist on the page) |
| 3 | Daily run, dedup, first-check digest per source, email via Resend |
| 4 | Telegram alerts (free Bot API), per-channel delivery ledger so retries never double-send |
| 5 | Next.js dashboard: stats, notices with filters, sources, runs, settings |
| 6 | **YouTube sources** – channel / `@handle` / playlist via YouTube's public feeds (no API key), single videos via the watch page; titles + descriptions go through the same extraction |
| 7 | **Study plans** – "I applied" → reads the notification PDF's syllabus, searches the web (Tavily), LLM builds a weighted topic list, finds free videos / previous papers / mock tests / notes (links checked), and a day-by-day plan up to the exam (learn → weekly revision → mock tests → final revision). Re-plans automatically when the official exam date appears, keeps finished topics. Optional daily reminder of today's tasks. |

## Run locally (Docker)

```bash
cp .env.example .env          # fill in at least APP_PASSWORD, JWT_SECRET, GEMINI_API_KEY (or GROQ)
docker compose up --build
```

- Dashboard: http://localhost:3000 (log in with `APP_PASSWORD`); deployed: https://govjob-alert.vercel.app
- API docs: http://localhost:8000/docs; deployed: https://govjob-alert.onrender.com/docs
- `scheduler` runs `run_checks.py` every hour (daily check at the configured hour, alerts, study-plan jobs, reminder).

Optional keys: `RESEND_API_KEY` + `NOTIFY_EMAIL` (email), `TELEGRAM_BOT_TOKEN` (Telegram, then
`docker compose run --rm api python -m app.cli telegram-chat --save`), `TAVILY_API_KEY` (study resources).

## Using it

1. **Sources** → add URLs (job pages, PDF notifications, YouTube channels like `https://www.youtube.com/@SSC`), or bulk import.
2. The daily check finds notices; the first check of a source sends one digest of currently open notices, later checks alert only on new ones.
3. **Notices** → press **I applied** on a recruitment notice. Choose hours/day, language and (optionally) the exam date.
4. **Study plans** → watch it research (usually < 1 minute), then tick tasks off. Change hours or exam date any time; the plan is rebuilt from today.
5. **Settings** → turn on *Daily reminder* to get today's tasks on email / Telegram.

## Useful commands

```bash
docker compose run --rm api python run_checks.py --force          # run the daily check now
docker compose run --rm api python run_checks.py --notify-only    # only alerts, jobs, reminder
docker compose run --rm api python -m app.cli fetch <url>         # what the fetcher sees (works for YouTube too)
docker compose run --rm api python -m app.cli extract <url>       # fetch + LLM extraction, printed
docker compose run --rm api python -m app.cli jobs                # run queued study-plan jobs now
```

## Tests

```bash
cd backend
createdb govjob_test                                  # name must end with _test (tables are dropped)
TEST_DATABASE_URL=postgresql+asyncpg://govjob:govjob@localhost:5432/govjob_test pytest -q
cd ../web && npm ci && npm run typecheck && npm run build
```

All external services (LLM, Tavily, YouTube, Resend, Telegram) are faked in tests.

## Deploy for free (₹0)

| Part | Service (free plan) | Notes |
|---|---|---|
| Database | **Neon** Postgres | 1 GB, never expires, sleeps when idle |
| API | **Render** web service (Docker) | sleeps after 15 min idle; first request then takes ~1 min |
| Dashboard | **Vercel** Hobby | Next.js, always on |
| Hourly job | **GitHub Actions** (`.github/workflows/checks.yml`) | replaces a paid cron; the browser is only installed for the daily check |

### 1. Push the code to GitHub
Create an empty repository on github.com (no README), then in this folder:
```bash
git init
git add .
git status            # .env must NOT be listed
git commit -m "GovJob Alert"
git branch -M main
git remote add origin https://github.com/<you>/govjob-alert.git
git push -u origin main
```
Public repo: unlimited free Actions minutes (your keys stay secret either way). Private repo: also fine,
the hourly job uses roughly half of the free monthly allowance.

### 2. Database – Neon
neon.com → sign up → New project, region **AWS Asia Pacific (Singapore)** → *Connect* → turn **Connection pooling OFF**
and copy the connection string (host must **not** contain `-pooler`; the app needs a direct connection for its run lock).
It looks like `postgresql://user:pass@ep-xxx.ap-southeast-1.aws.neon.tech/neondb?sslmode=require` – use it as is.

### 3. API – Render
render.com → sign up with GitHub → *New* → *Web Service* → pick the repo →
- Language **Docker**, Root Directory **`backend`**, Region **Singapore**, Instance type **Free**
- Docker Command: leave it **empty** (the image migrates the database and starts on `$PORT` by itself)
- Health Check Path (Advanced): `/healthz`
- Environment variables: `DATABASE_URL` (Neon), `APP_PASSWORD` (strong!), `JWT_SECRET` (long random string),
  `GEMINI_API_KEY`, `TAVILY_API_KEY`, `RESEND_API_KEY`, `TELEGRAM_BOT_TOKEN`, `NOTIFY_EMAIL`,
  `PLAYWRIGHT_ENABLED=false`, and – after step 4 – `CORS_ORIGINS` and `DASHBOARD_URL` = your Vercel URL.

(`render.yaml` describes the same service as a Blueprint, if you prefer that route.)
Check: `https://<your-api>.onrender.com/health` shows `{"status":"ok"}` (this project: https://govjob-alert.onrender.com/health).

### 4. Dashboard – Vercel
vercel.com → sign up with GitHub → *Add New Project* → the repo → Root Directory **`web`** →
Environment Variable `NEXT_PUBLIC_API_URL` = `https://<your-api>.onrender.com` → Deploy.
(This project: `NEXT_PUBLIC_API_URL` = `https://govjob-alert.onrender.com`, dashboard at https://govjob-alert.vercel.app.)
Then put the Vercel URL into Render's `CORS_ORIGINS` and `DASHBOARD_URL` (Render redeploys by itself).

### 5. Hourly job – GitHub Actions
Repo → Settings → Secrets and variables → Actions → *New repository secret* for each:
`DATABASE_URL`, `APP_PASSWORD`, `JWT_SECRET`, `GEMINI_API_KEY`, `TAVILY_API_KEY`, `RESEND_API_KEY`,
`TELEGRAM_BOT_TOKEN`, `NOTIFY_EMAIL`, `DASHBOARD_URL` (same values as on Render).
Then Actions tab → *hourly-run* → *Run workflow* (tick "force") to test it. After that it runs every hour by itself;
the daily source check happens at the check hour set in the dashboard's Settings (IST).

### 6. Sites that block foreign servers – run the daily check from your PC (optional)
Some official sites (all `*.rrb*.gov.in`, `rrbapply.gov.in`, `indianrailways.gov.in`) only answer Indian IP addresses,
so GitHub (US) and Render (Singapore) get HTTP 404 / timeouts. To check them from your Windows PC in India:
```powershell
# needs backend/.venv (pip install -r backend/requirements.txt; python -m playwright install chromium)
# and NEON_DATABASE_URL_UNPOOLED=<Neon direct connection string> in the root .env
powershell -ExecutionPolicy Bypass -File scripts\install-daily-task.ps1      # daily at 08:00, catches up after boot
powershell -ExecutionPolicy Bypass -File scripts\run-daily-check.ps1 -Force  # test now; log in logs\daily-check.log
```
The daily check runs once per day, whichever runs first (PC at 08:00, GitHub at :53 IST), so the GitHub job stays
as the backup when the PC is off. For a cloud backup of RRB notices, add a source that is reachable from abroad,
e.g. `https://www.freejobalert.com/railway-jobs/` with keywords `RRB, RRC`.

Notes
- GitHub pauses scheduled workflows in a repository with no commits for 60 days – re-enable it on the Actions tab.
- A failed hourly run (e.g. a bad key) shows as a red X in the Actions tab and GitHub emails you.
- Moving your local data: `pg_dump` from the Docker database and `psql` into Neon, or just re-add sources (bulk import).

## Project layout

```
backend/app/
  services/fetcher.py      httpx + Playwright + PDF fetching
  services/youtube.py      Stage 6: YouTube channels / playlists / videos
  services/extraction.py   LLM notice extraction + grounding
  services/runner.py       daily run (check → persist → notify)
  services/research.py     Stage 7: syllabus research, resources, plan
  services/planner.py      deterministic day-by-day scheduler
  services/jobs.py         Postgres job queue (FOR UPDATE SKIP LOCKED)
  services/reminders.py    daily study reminder
  routers/                 REST API (/api/...)
web/src/app/(app)/         dashboard pages (applications/ = study plans)
```
