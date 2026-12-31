# Ubuntu Setup Guide (Beginner-Friendly)

1. Install Python 3.11+ and `venv` (if not already installed):
   ```bash
   sudo apt update
   sudo apt install -y python3 python3-venv python3-pip fonts-dejavu
   ```
2. Navigate to the project folder and create a virtual environment:
   ```bash
   cd hiring-bhaiya
   python3 -m venv .venv
   source .venv/bin/activate
   ```
3. Install dependencies:
   ```bash
   pip install -r requirements.txt
   ```
4. Copy the example environment file (never commit `.env` to GitHub):
   ```bash
   cp .env.example .env
   ```
5. Generate the brand logo, cover banner, and post templates:
   ```bash
   python scripts/generate_brand_assets.py
   ```
6. Start the local dashboard:
   ```bash
   python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
   ```
7. Open `http://127.0.0.1:8000` in your browser.
