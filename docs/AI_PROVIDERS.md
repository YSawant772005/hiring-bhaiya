# AI Providers & Budget Guide

You do **not** need a paid AI key to run Hiring Bhaiya.

| Provider | Cost / Key Needed | Setup |
|---|---|---|
| **Local Template** (default) | Free, offline, no key | Works out of the box |
| **Google Gemini API** | Free tier has daily/RPM limits | https://aistudio.google.com/app/apikey |
| **OpenRouter** | Free models available with rate limits | https://openrouter.ai/keys |

## Safety Rules Built In
- Configurable **Daily AI Request Budget** (default: 30 requests/day).
- Automatic **429 / quota-exhausted circuit breaker** — stops retrying a quota-exhausted provider for the rest of the day and falls back to the next provider or local templates.
- API keys are masked (`AIza••••1234`) in all Settings responses and never written to logs.
