# Official Instagram Graph API Setup (Hands-Free Auto-Publishing)

This enables **100% hands-free, zero drag-and-drop** publishing of **2 Reels/day (01:30 PM & 07:00 PM IST)** and **1080×1080 Job Cards** using **Meta's official Instagram Graph API** (`instagram_content_publish`).

> Never use unofficial password bots, scrapers, or auto-DM scripts — Instagram bans accounts for those.

## One-Time Setup (5–10 Minutes)

1. **Switch `@hiring_bhaiyaa` to a Professional Account (free):**
   - Instagram mobile app → **Settings → Account type and tools → Switch to professional account** (choose **Creator** or **Business**).
2. **Link a Free Facebook Page:**
   - Meta's Graph API requires an Instagram Professional account linked to a Facebook Page (even a simple **Hiring Bhaiya** Page).
3. **Create a Free Meta Developer App:**
   - Go to https://developers.facebook.com/ → **My Apps → Create App → Business**.
   - Add **Instagram Graph API** with permissions:
     - `instagram_basic`
     - `instagram_content_publish`
     - `instagram_manage_comments` *(optional, for auto-posting the official links comment)*
4. **Generate a Long-Lived Access Token & find your `INSTAGRAM_USER_ID`:**
   - Use Meta's **Graph API Explorer** to exchange your token for a long-lived user/page token.
5. **Add These 3 Values in Render & GitHub Actions:**
   - `INSTAGRAM_AUTOPUBLISH_ENABLED` = `true` *(leave `false` until tested)*
   - `INSTAGRAM_USER_ID` = `<your numeric IG Business ID>`
   - `INSTAGRAM_ACCESS_TOKEN` = `<your long-lived Meta token>`

## What's Already Built in This Repo
- **Official Graph API client:** `app/services/instagram.py` (`publish_image_post`, `publish_reel`, `add_comment`)
- **Cloud schedule workflow:** `.github/workflows/instagram-scheduled-publish.yml` (`01:30 PM IST` & `07:00 PM IST` daily)
- **Voiceover Reel generator:** `scripts/generate_reel_v2.py` & `scripts/generate_week_pack.py` (1080×1920 H.264 + AAC, Indian English voiceover, upbeat background beat, burned-in captions)
