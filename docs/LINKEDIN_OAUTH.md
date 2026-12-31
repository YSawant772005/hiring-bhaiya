# Official LinkedIn OAuth & API Setup Guide

Hiring Bhaiya keeps LinkedIn in **Manual Mode** by default because posting to a LinkedIn Company Page via API requires LinkedIn's **Community Management API** approval.

## Required Product & Permissions
- **Product:** Community Management API (in LinkedIn Developer Portal)
- **Scopes:** `w_organization_social`, `r_organization_social`
- **Page Role Required:** `ADMINISTRATOR` or `CONTENT_ADMIN` on the Company Page
- **Endpoint Used:** `POST https://api.linkedin.com/rest/posts` with `author: urn:li:organization:{id}`

## Important Limitations
- LinkedIn typically requires a registered legal entity, business email verification, a website, and a privacy policy URL before approving `w_organization_social`.
- Requesting `w_organization_social` before approval causes an OAuth `403` / invalid scope error.
- Never use LinkedIn password automation, browser scraping, or unofficial posting tools.

## Manual Fallback (Works Immediately)
While API access is pending or unavailable:
1. Approve drafts in **Content Studio**.
2. Click **Copy Post** and download/upload the generated PNG card from `data/generated/`.
3. Publish directly on your LinkedIn Company Page.
4. Click **Mark Manually Published** so analytics and duplicate-prevention stay accurate.

## Enabling Official OAuth Later
1. Create an app at https://developer.linkedin.com/ and apply for **Community Management API**.
2. Set redirect URI to `http://127.0.0.1:8000/api/linkedin/callback`.
3. Add `LINKEDIN_ENABLED=true`, `LINKEDIN_CLIENT_ID`, `LINKEDIN_CLIENT_SECRET`, and `LINKEDIN_ORGANIZATION_URN` to your local `.env` (never commit `.env`).
4. Click **Start Official OAuth** in **Settings**.
