# Hiring Bhaiya — LinkedIn Setup Pack (Personal Profile -> Future Company Page)

This guide sets up your existing personal LinkedIn profile as the official **Hiring Bhaiya** presence right now—with zero bots, zero spam, and zero risk of account restriction—until LinkedIn lifts the Company Page creation threshold on your account.

- **Target Personal Profile:** `https://www.linkedin.com/in/zara-undefined-1488b9459/`
- **Current Status:** 0 connections; Company Page creation currently blocked by LinkedIn's new-account / connection threshold.
- **Operating Mode:** **Manual Mode** from the Hiring Bhaiya cloud dashboard (`Approve` -> `Copy Post` + download PNG card -> post on LinkedIn -> `Mark Manually Published`).

---

## 1. Brand Assets Mapping (`app/static/assets/`)

All brand graphics use the **Hiring Bhaiya** Navy (`#14213D`) and Yellow (`#FFD43B`) palette. Upload the exact matching file for each placement:

| Placement | Exact File in Repo | Dimensions | Notes |
|---|---|---|---|
| **Personal Profile Photo** *(Phase 1)* | `app/static/assets/hiring-bhaiya-logo.png` | `800 x 800` | Square HB badge + wordmark; crops cleanly into LinkedIn's circular avatar. |
| **Personal Profile Cover Banner** *(Phase 1)* | `app/static/assets/hiring-bhaiya-personal-banner.png` | `1584 x 396` | Sized for LinkedIn Personal Profiles (4:1 ratio); text is shifted right (`x >= 460`) so your circular avatar never covers it. |
| **Future Company Page Logo** *(Phase 2)* | `app/static/assets/hiring-bhaiya-logo.png` | `800 x 800` | Reuse the exact same square logo for brand continuity. |
| **Future Company Page Cover Banner** *(Phase 2)* | `app/static/assets/hiring-bhaiya-banner-2x.png` *(preferred)* or `app/static/assets/hiring-bhaiya-banner.png` | `2256 x 382` *(2x retina)* / `1128 x 191` | Company Page 1128x191 aspect ratio (use `2x` for sharper rendering on Retina/mobile screens). |
| **Sample Post Cards** *(Reference)* | `app/static/assets/template-job-post.png`, `app/static/assets/template-roundup-post.png` | `1080 x 1080` | Daily run drafts automatically generate bespoke `1080 x 1080` cards in this exact style. |

---

## 2. Ready-to-Paste Personal Profile Copy

### A. Display Name Guidance (LinkedIn Policy-Compliant)

LinkedIn's User Agreement requires **Personal Profiles** to use a real person's First and Last Name in the name fields (putting a brand-only name like "Hiring Bhaiya" in First/Last Name can trigger an ID-verification lock on a brand-new 0-connection account).

**Recommended compliant setup:**
1. Click the **Edit (pencil)** icon on your profile intro card.
2. Replace the `"undefined"` placeholder in your Last Name with your real name (e.g., **First Name:** `Zara` | **Last Name:** `<Your Real Last Name>`).
3. Put **Hiring Bhaiya** front and center in:
   - Your **Headline** (see below)
   - Your **Cover Banner** (`hiring-bhaiya-personal-banner.png`)
   - Your **Profile Photo** (`hiring-bhaiya-logo.png`)
   - A current **Experience** entry: **Title:** `Founder & Job Curator` | **Company:** `Hiring Bhaiya`

> This keeps your personal account 100% compliant with LinkedIn rules while looking unmistakably like **Hiring Bhaiya** to every visitor.

---

### B. Headline (149 / 220 characters — Ready to Paste)

```text
Hiring Bhaiya | Curating Verified Indian Fresher Jobs, Internships & Off-Campus Drives (0–2 Yrs) | Direct Company Career Links — Zero Fees, Zero Spam
```

*(149 characters, well within LinkedIn's 220-character limit.)*

---

### C. About / Bio (1,205 / 2,600 characters — Ready to Paste)

```text
Welcome to Hiring Bhaiya — your daily companion for verified Indian fresher jobs, internships, and off-campus drives (0–2 years experience).

Why Hiring Bhaiya exists:
Job hunting as a student or early-career graduate in India shouldn't mean wading through expired links, engagement-bait "Comment Interested" traps, or fake urgency. Every opening shared here comes directly from official company career boards (Greenhouse, Lever, Ashby, and verified employer pages) so you always apply straight at the source.

What we share daily:
• Software, Data, Product, and Operations roles for 0–2 years experience
• Paid internships & off-campus fresher drives across Bengaluru, Mumbai, Delhi NCR, Hyderabad, Pune, and Pan-India Remote
• Clear role details (location, type, work mode) with zero invented promises
• Direct employer apply links in every post — no middlemen, no registration fees

Our 100% Free-for-Candidates Promise:
• Never pay anyone for referrals, interviews, or "placement guarantees"
• Zero clickbait, zero fake deadlines, and zero spam DMs
• Any sponsored or affiliate resource is always clearly labeled (#Sponsored / #ad)

Follow or connect to get verified morning job roundups in your feed!
```

*(1,205 characters, well within LinkedIn's 2,600-character limit.)*

---

### D. Custom Public Profile URL Suggestion

Your current URL (`zara-undefined-1488b9459`) contains `undefined` and random digits. Update it in **Settings -> Public Profile & URL** (top-right **Edit public profile & URL** on your profile page):

- **Primary option:** `hiring-bhaiya-india` -> `https://www.linkedin.com/in/hiring-bhaiya-india/`
- **Alternative if taken:** `zara-hiring-bhaiya` -> `https://www.linkedin.com/in/zara-hiring-bhaiya/`
- **Backup:** `hiring-bhaiya-jobs` -> `https://www.linkedin.com/in/hiring-bhaiya-jobs/`

---

### E. First Welcome Post + Hashtag Pack (Ready to Paste)

```text
Starting something simple and useful for Indian students, freshers, and early-career builders: Hiring Bhaiya.

Every morning, I'll share verified fresher jobs, internships, and off-campus openings (0–2 years experience) sourced directly from official company career pages — with zero fake urgency, zero "comment interested" traps, and zero fees.

What you can expect here:
- Direct employer apply links (Greenhouse, Lever, Ashby & official career portals)
- Honest role summaries (location, work mode, experience)
- Daily morning roundups across Bengaluru, Mumbai, Delhi NCR, Hyderabad, Pune & Remote India

If you're currently looking for an internship or your first full-time role — or know someone who is — feel free to connect or follow along. Let's make fresher hiring cleaner and more transparent.

#HiringBhaiya #FresherJobsIndia #IndiaInternships #OffCampusDrive #EntryLevelJobs #TechJobsIndia #CampusToCorporate #CareerIndia
```

*(Tip: Attach `app/static/assets/hiring-bhaiya-logo.png` or `app/static/assets/template-roundup-post.png` to your Welcome Post so it stands out in the feed.)*

---

## 3. Beginner Step-by-Step Checklist

### Phase 1: Now — Personal Account + Cloud Dashboard (Manual Mode)

1. **Fix Name & Custom URL:**
   - Open `https://www.linkedin.com/in/zara-undefined-1488b9459/`.
   - Edit your profile name to remove `"undefined"` (use your real First + Last Name).
   - Click **Edit public profile & URL** and claim `hiring-bhaiya-india` (or `zara-hiring-bhaiya`), and ensure **Profile's public visibility** is set to **ON**.
2. **Upload Brand Graphics:**
   - Click the profile photo -> upload `app/static/assets/hiring-bhaiya-logo.png`.
   - Click the cover banner camera icon -> upload `app/static/assets/hiring-bhaiya-personal-banner.png`.
   - Preview on both desktop and mobile to confirm the circular avatar does not cover any text.
3. **Paste Headline, About & Experience:**
   - Paste the **Headline** and **About** copy from Section 2.
   - Add an **Experience** entry: Title `Founder & Job Curator`, Company `Hiring Bhaiya`, Location `India`, Description summarizing daily verified job curation.
   - Enable **Creator Mode / Follow** button in LinkedIn settings (if available on your account) so visitors can click **Follow** easily without needing a connection slot.
4. **Publish Your First Welcome Post:**
   - Paste the **First Welcome Post** from Section 2E and attach `hiring-bhaiya-logo.png`.
5. **Run Your Daily Routine from the Cloud Dashboard:**
   - Your free GitHub Actions morning schedule runs automatically every day (Mon–Sun) and leaves verified `pending_review` drafts + PNG cards waiting in **C. Content Studio**.
   - Open your deployed cloud dashboard -> review the job link and card -> click **Approve**.
   - Click **Copy Post**, download the generated PNG card, paste & publish on LinkedIn, and click **Mark Manually Published** in the dashboard.
6. **Grow Connections Organically (Strictly Zero Bots/Spam):**
   - Connect only with real classmates, college peers, alumni, recruiters, and people who genuinely engage with your posts (include a short personal note).
   - **Never** use automated connection tools, browser extensions, auto-DM bots, password/OTP sharing, or mass cold-invite scripts — those trigger instant LinkedIn restrictions on new accounts.

---

### Phase 2: Later — Company Page Conversion & Official API Notice

Once your account reaches LinkedIn's connection & account-age threshold and the **Create a Company Page** button becomes available:

1. **Create the Company Page:**
   - Go to **For Business** (top navbar) -> **Create a Company Page** -> select **Company**.
   - Name: `Hiring Bhaiya` | Public URL: `linkedin.com/company/hiring-bhaiya` (or `hiring-bhaiya-india`).
   - Industry: `Staffing and Recruiting` or `Information Technology & Services` | Size: `0-1 employees`.
2. **Upload Company Page Assets:**
   - Logo: `app/static/assets/hiring-bhaiya-logo.png` (`800 x 800`)
   - Cover Banner: `app/static/assets/hiring-bhaiya-banner-2x.png` (`2256 x 382`) — fall back to `hiring-bhaiya-banner.png` (`1128 x 191`) if needed.
3. **Migrate & Invite Organically:**
   - Link your personal profile's `Hiring Bhaiya` Experience entry to the new official Company Page.
   - Use LinkedIn's built-in **Invite connections** tool (100 credits/month) to invite interested connections organically.
   - Keep publishing via **Manual Mode** (`Copy Post` + PNG card -> Company Page -> `Mark Manually Published`).
4. **Optional Future API Publishing (`w_organization_social`):**
   - Official automated publishing (`LINKEDIN_ENABLED=true`) only supports Company Pages (`urn:li:organization:{id}`) and requires LinkedIn's **Community Management API** approval (`w_organization_social`, `r_organization_social`), which typically requires a registered business entity, verified domain email, and privacy policy URL.
   - Leave `LINKEDIN_ENABLED=false` until Community Management API access is officially approved (see `docs/LINKEDIN_OAUTH.md`).
