# Hiring Bhaiya Job Engine

A free-first, cloud-ready, approval-gated job discovery and LinkedIn content management system built for **Hiring Bhaiya**.

- **Zero paid services required** (Python + FastAPI + SQLite + Pillow + Vanilla JS dashboard + zero-cost local template drafting).
- **Strictly off-laptop cloud operation**: Containerized with Docker (`Dockerfile`), ready for Render Free (`render.yaml`) or Hugging Face Spaces, with **Monday–Sunday 07:47 AM IST** automation via GitHub Actions—no local laptop servers, Task Scheduler, or local cron needed.
- **Crash-safe & resumable**: Checkpointed per-item pipeline (`discover` -> `verify_dedup` -> `generate_drafts`), non-blocking `Start Run` polling, automatic interrupted-run recovery & resume, and optional Private GitHub Gist state sync for ephemeral free-tier containers.
- **Safe & compliant**: Uses only permitted public job-board APIs (India-friendly Greenhouse, Lever, and Ashby starter boards, RSS/Atom feeds, plus an offline demo sample feed). No scraping, no password/OTP storage, no unofficial LinkedIn automation, and no invented job details.
- **Approval-gated**: Uncertain/non-active listings stay excluded from the publish queue, and no post can be published (or marked manually published) until you explicitly click **Approve**.
- **Works on Ubuntu & Windows** (for code editing, testing, and Git).

## Quick Cloud Launch (Recommended — Zero Local Daemons)

Follow the beginner step-by-step **[Cloud Deploy & Mon–Sun Automation Guide](docs/CLOUD_DEPLOY_GUIDE.md)**:

1. Push this repository to a free GitHub account.
2. Deploy on **Render Free** using `render.yaml` (auto-generates `SECRET_KEY`, `DASHBOARD_PASSCODE`, and `AUTOMATION_API_TOKEN`).
3. Configure **Private GitHub Gist Sync** (`STATE_SYNC_GIST_ID` + `STATE_SYNC_GITHUB_TOKEN`) so morning drafts survive free-tier container sleep.
4. Set GitHub Actions variable `DASHBOARD_URL` and secret `AUTOMATION_API_TOKEN` for automatic **Mon–Sun 07:47 AM IST** morning runs (`.github/workflows/daily-morning-hunt.yml`).
5. Review `pending_review` drafts in **C. Content Studio**, click **Approve**, copy post + download PNG card, post manually on LinkedIn, and click **Mark Manually Published**.

## Local Development & Verification Only (Ubuntu or Windows)

*(For running tests or inspecting the code locally—do not leave background servers or schedulers running on your laptop.)*

```bash
cd hiring-bhaiya
python3 -m venv .venv
source .venv/bin/activate      # On Windows PowerShell: .venv\Scripts\Activate.ps1
pip install -r requirements.txt
cp .env.example .env           # On Windows: copy .env.example .env
python scripts/generate_brand_assets.py
python -m pytest -v
```

### Headless CLI & Docker Check

```bash
# Run a live pipeline against India-friendly starter boards (template fallback, no API keys)
python -m app.cli daily-run --no-sample --max-drafts 5

# Build the production container image
docker build -t hiring-bhaiya-job-engine:local .
```

## Folder Structure

```text
hiring-bhaiya/
├── .github/workflows/
│   ├── daily-morning-hunt.yml # Mon–Sun 07:47 AM IST cloud workflow
│   └── ci.yml                 # Pytest + Docker build CI check
├── app/
│   ├── main.py                # FastAPI server, passcode/token auth, lazy graphics & API
│   ├── cli.py                 # Headless CLI (daily-run, trigger-cloud, export/import-state)
│   ├── config.py              # Cloud-aware env config (PORT, DATA_DIR, auth, Gist sync)
│   ├── database.py            # SQLite schema v2, India starter boards & recovery helpers
│   ├── schemas.py             # Pydantic validation models
│   ├── services/
│   │   ├── discovery.py       # Greenhouse, Lever, Ashby, RSS & sample adapters + India filters
│   │   ├── verification.py    # URL normalisation, dedup, link checks & strict eligibility
│   │   ├── ai_providers.py    # Gemini, OpenRouter & zero-cost template fallback
│   │   ├── content.py         # Brand-voice LinkedIn post, roundup & lazy PNG generator
│   │   ├── graphics.py        # Pillow branded logo, banners & 1080x1080 card generator
│   │   ├── linkedin.py        # Official OAuth 2.0 scaffold (CSRF-protected) + Manual Mode
│   │   ├── pipeline.py        # Checkpointed, resumable, idempotent Daily Run engine
│   │   └── state_sync.py      # Snapshot export/import & Private GitHub Gist persistence
│   ├── templates/index.html   # Passcode-ready 6-tab Vanilla JS dashboard
│   └── static/                # CSS, JS & generated brand PNG assets (app/static/assets/)
├── data/                      # SQLite DB & generated PNG post cards (gitignored)
├── docs/                      # Cloud deploy, LinkedIn setup, monetization & operator guides
├── scripts/                   # Local brand asset generator (6 PNGs)
├── tests/                     # Automated pytest suite (40 tests)
├── Dockerfile                 # Single-worker cloud container with DejaVu fonts
├── .dockerignore
├── render.yaml                # Render Free Docker Blueprint
├── pyproject.toml             # Pytest pythonpath configuration
├── .env.example
├── .gitignore
└── requirements.txt
```

## Documentation

- [Cloud Deploy & Mon–Sun Automation Guide](docs/CLOUD_DEPLOY_GUIDE.md)
- [LinkedIn Setup Pack (Personal Profile -> Future Company Page)](docs/LINKEDIN_SETUP_PACK.md)
- [Compliant Monetization Guide](docs/MONETIZATION_GUIDE.md)
- [Daily Operator Guide](docs/DAILY_GUIDE.md)
- [AI Providers & Quota Guide](docs/AI_PROVIDERS.md)
- [LinkedIn OAuth & Official API Setup](docs/LINKEDIN_OAUTH.md)
- [Ubuntu Setup Guide](docs/UBUNTU_SETUP.md)

## Running Tests

```bash
python -m pytest -v
```

Currently **40 automated tests** cover discovery adapters & Indian city filters, verification & eligibility gates, template fallback & editorial drafts, brand assets, API auth/SSRF/CSRF/state-sync/lazy-graphics, and checkpointed pipeline crash-recovery/resume.
