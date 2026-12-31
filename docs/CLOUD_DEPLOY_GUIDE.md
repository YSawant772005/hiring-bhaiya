# Hiring Bhaiya — Free Cloud Deploy & Mon–Sun Automation Guide

Deploy and run **Hiring Bhaiya Job Engine** completely in the cloud at **$0/month**—with **strictly no local laptop servers, no Windows Task Scheduler, and no local cron jobs**.

Your laptop is only used to push the code to GitHub once (from Ubuntu or Windows) and then open your browser each morning to review and approve drafts.

---

## Architecture Overview (100% Free-Tier Cloud)

1. **GitHub Repository (Free):** Stores your code and runs the **Monday–Sunday 07:47 AM IST** morning automation via GitHub Actions (`.github/workflows/daily-morning-hunt.yml`).
2. **Render Free Web Service (or Hugging Face Spaces / Railway Free):** Hosts the containerized FastAPI dashboard (`Dockerfile` + `render.yaml`) with passcode protection (`DASHBOARD_PASSCODE`) and single-worker SQLite safety (`--workers 1`).
3. **Private GitHub Gist Sync (`STATE_SYNC_GIST_ID` + `STATE_SYNC_GITHUB_TOKEN`):** Free cloud JSON backup that preserves your discovered jobs, `pending_review` drafts, approvals, and run history across container restarts.

> **Important Confirmation:** You do **not** need to run `uvicorn`, Docker, Task Scheduler, or `crontab` on your personal laptop.

---

## Step 1: Push the Repository to GitHub (Free Account)

From **Ubuntu Terminal** or **Windows PowerShell** inside `hiring-bhaiya`:

```bash
git init
git add .
git commit -m "Initial Hiring Bhaiya cloud setup"
git branch -M main
```

1. Create a **Private** or **Public** repository on [github.com/new](https://github.com/new) (e.g., `hiring-bhaiya`).
   - *Tip:* A **Private** repository keeps your workflow history and Gist setup tidy while still providing free GitHub Actions minutes (2,000 free minutes/month on private repos; unlimited on public repos).
2. Push your `main` branch:

```bash
git remote add origin https://github.com/<your-username>/hiring-bhaiya.git
git push -u origin main
```

> Never commit a `.env` file or real API keys. `.gitignore` and `.dockerignore` exclude `.env` automatically.

---

## Step 2: Deploy the Cloud Dashboard (Render Free Blueprint)

### Option A: Render Free (`render.yaml` Blueprint — Recommended)

1. Sign up for a free account at [render.com](https://render.com) (sign in with GitHub).
2. Click **New +** -> **Blueprint**.
3. Connect your `hiring-bhaiya` GitHub repository. Render automatically detects `render.yaml`:
   - `runtime: docker`, `plan: free`
   - `healthCheckPath: /api/health`
   - `DEFAULT_AI_PROVIDER=template` (zero-cost local template drafting—no AI API key needed)
   - `LINKEDIN_ENABLED=false` (safe Manual Mode)
   - `SECRET_KEY`, `AUTOMATION_API_TOKEN`, and `DASHBOARD_PASSCODE` are **auto-generated securely** via `generateValue: true`.
4. Click **Apply** and wait ~3–5 minutes for the Docker build to finish.
5. Note your public dashboard URL at the top of the Render service page, e.g.:
   `https://hiring-bhaiya-job-engine.onrender.com`
6. Retrieve your auto-generated credentials:
   - In Render, open your service -> **Environment** tab.
   - Click the eye/reveal icon next to **`DASHBOARD_PASSCODE`** and copy it (you will type this in your browser to unlock the dashboard).
   - Click the eye/reveal icon next to **`AUTOMATION_API_TOKEN`** and copy it (you will paste this into GitHub Actions in Step 4).

### Option B: Free Alternatives (Hugging Face Spaces or Railway)

- **Hugging Face Spaces (Docker, Free CPU Basic):** Create a new Space -> select **Docker** -> push this repo (add `PORT=7860` or rely on HF's injected `PORT` env var, which `app/config.py` and `Dockerfile` read automatically). Set `DASHBOARD_PASSCODE`, `AUTOMATION_API_TOKEN`, `SECRET_KEY`, `DEFAULT_AI_PROVIDER=template`, and `LINKEDIN_ENABLED=false` in **Space Settings -> Variables and secrets**.
- **Railway (Free Trial / Hobby):** Connect your GitHub repo (`Dockerfile` is auto-detected) and configure the same environment variables from `.env.example`.

---

## Step 3: Set Up Private GitHub Gist Sync (Strongly Recommended on Render Free)

> **Why this matters on Render Free:** Render Free web services **spin down after 15 minutes of inactivity** and use an **ephemeral container filesystem**. When Render wakes up on a new deploy or cold restart, local files inside `/app/data` can reset—**which would wipe morning cron drafts if they are not backed up**. Configuring Private GitHub Gist sync ensures your dashboard automatically pulls saved state on startup and pushes updates after every run, draft approval, or edit.

1. Go to [gist.github.com](https://gist.github.com) and create a **Secret Gist** (private):
   - **Filename:** `hiring_bhaiya_state.json`
   - **Content:** `{}`
   - Click **Create secret gist**.
2. Copy the **Gist ID** from the browser URL:
   `https://gist.github.com/<your-username>/<GIST_ID>` -> the long hex string at the end is your `STATE_SYNC_GIST_ID`.
3. Create a GitHub Personal Access Token (classic or fine-grained):
   - Classic token ([github.com/settings/tokens](https://github.com/settings/tokens)): enable **only** the `gist` scope.
   - Copy the token (`STATE_SYNC_GITHUB_TOKEN`).
4. Add both values in **Render -> Service -> Environment**:
   - `STATE_SYNC_GIST_ID` = `<your-gist-id>`
   - `STATE_SYNC_GITHUB_TOKEN` = `<your-github-token>`
   - Save changes (Render will redeploy cleanly with persistence active).

*(Note: `export_state_dict` automatically excludes `gemini_api_key_override`, `openrouter_api_key_override`, `linkedin_oauth_state`, and `linkedin_tokens`, so secrets are never written to the Gist.)*

---

## Step 4: Configure Monday–Sunday Cloud Morning Automation (GitHub Actions)

`.github/workflows/daily-morning-hunt.yml` is already configured with:

- **Schedule:** `cron: "17 2 * * *"` — runs **Monday through Sunday every day at 07:47 AM IST** (`02:17 UTC`). Using `:17` instead of `:00` avoids top-of-the-hour GitHub Actions queue delays.
- **Manual Trigger (`workflow_dispatch`):** You can trigger a run anytime from the GitHub **Actions** tab.

### Connect GitHub Actions to Your Cloud Dashboard

In your GitHub repository, go to **Settings -> Secrets and variables -> Actions**:

1. Click the **Variables** tab -> **New repository variable**:
   - Name: `DASHBOARD_URL`
   - Value: `https://your-service-name.onrender.com` *(no trailing slash)*
2. Click the **Secrets** tab -> **New repository secret**:
   - Name: `AUTOMATION_API_TOKEN`
   - Value: *(paste the exact `AUTOMATION_API_TOKEN` you copied from Render in Step 2)*
3. *(Optional, for standalone fallback mode if `DASHBOARD_URL` is ever left blank)* Add Secrets:
   - `STATE_SYNC_GIST_ID`
   - `STATE_SYNC_GITHUB_TOKEN`

### Test It Right Now

1. Open the **Actions** tab in your GitHub repository.
2. Click **Daily Morning Job Hunt (Mon-Sun)** -> **Run workflow** -> click **Run workflow**.
3. Wait ~1–2 minutes:
   - GitHub Actions runs `python -m app.cli trigger-cloud --timeout 600`.
   - It wakes your Render container via `/api/health`, starts the pipeline via `POST /api/runs/start`, polls until completion, and prints a summary in the Actions run page.
   - *(If `DASHBOARD_URL` is not set, the workflow automatically runs `python -m app.cli daily-run` in standalone mode and uploads `artifacts/` + `data/generated/*.png` for 30 days.)*

> **GitHub Actions 60-Day Inactivity Rule:** On public repositories, GitHub automatically disables scheduled (`cron`) workflows if there are no commits/pushes to the repository for **60 consecutive days**. If you see a banner or notice that morning runs paused after 60 days without code changes, simply open **Actions -> Daily Morning Job Hunt (Mon-Sun)** and click **Enable workflow** (or make a small commit/push).

---

## Step 5: Your Daily 5-Minute Morning Cloud Routine

Every morning after **07:47 AM IST** (Monday–Sunday):

1. Open your Render dashboard URL in your phone or laptop browser (first load after spin-down takes ~30–50 seconds while Render wakes up).
2. Enter your **`DASHBOARD_PASSCODE`** in the **Dashboard Passcode Unlock** bar and click **Unlock Dashboard**.
   - If a previous run was ever interrupted mid-way during a container restart, you'll see an **"Interrupted Run Detected — Resume Safely"** banner with a one-click **Resume Run** button—no duplicate drafts will be created.
   - You can also click **Run Daily Job Hunt** anytime on **A. Daily Run** to trigger an on-demand cloud run with live stage progress.
3. Open **B. Job Library** (optional) to double-check employer URLs and verification status (`confirmed` / `partially_verified`). Uncertain or expired roles are automatically kept out of the publish queue.
4. Open **C. Content Studio**:
   - Review `pending_review` drafts and their generated `1080x1080` PNG post cards (regenerated automatically on demand even after container restarts).
   - Edit caption/hashtags if desired, then click **Approve**. *(No post can be marked published without explicit approval.)*
   - Click **Copy Post**, download the PNG card image, paste and publish manually on your LinkedIn profile (`docs/LINKEDIN_SETUP_PACK.md`), and click **Mark Manually Published** in the dashboard.

---

## Troubleshooting Quick Reference

| Symptom | Fix |
|---|---|
| Dashboard shows `Dashboard Passcode Unlock` | Copy `DASHBOARD_PASSCODE` from Render **Environment** tab and unlock once (sets an `HttpOnly` cookie for 30 days). |
| Morning Actions job says `HTTP 401` | Confirm `AUTOMATION_API_TOKEN` in GitHub **Secrets** matches `AUTOMATION_API_TOKEN` in Render **Environment** exactly. |
| Drafts disappeared after Render slept | Complete **Step 3** (`STATE_SYNC_GIST_ID` + `STATE_SYNC_GITHUB_TOKEN`) in Render **Environment** so state restores on wake-up. |
| Morning cron stopped after 2 months | GitHub paused the schedule due to 60-day repo inactivity—click **Enable workflow** in the GitHub **Actions** tab. |
