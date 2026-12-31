"""Provider-independent AI service with budget tracking and safe fallbacks.

Supported providers:
- gemini:      Google Gemini API (requires GEMINI_API_KEY)
- openrouter:  OpenRouter API (requires OPENROUTER_API_KEY)
- template:    Built-in deterministic Hiring Bhaiya templates (zero cost, no key needed)

Design rules:
- Never assume unlimited free quota.
- Never repeatedly retry quota-exhausted (HTTP 429) requests.
- Never expose API keys in logs or API responses.
- Fall back gracefully to another configured provider or local template.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

import httpx

from app.config import settings
from app.database import get_conn, get_setting, utc_now_iso


@dataclass
class AIResponse:
    text: str
    provider: str
    model: str
    estimated_tokens: int
    exact_tokens: int | None = None
    fallback_used: bool = False
    warning: str = ""


class QuotaExhaustedError(RuntimeError):
    """Raised when an AI provider reports quota exhaustion or rate limiting."""


def _today() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def get_effective_key(provider: str) -> str:
    if provider == "gemini":
        override = (get_setting("gemini_api_key_override", "") or "").strip()
        return override or settings.gemini_api_key
    if provider == "openrouter":
        override = (get_setting("openrouter_api_key_override", "") or "").strip()
        return override or settings.openrouter_api_key
    return ""


def get_effective_model(provider: str) -> str:
    if provider == "gemini":
        return (get_setting("gemini_model", "") or settings.gemini_model).strip()
    if provider == "openrouter":
        return (get_setting("openrouter_model", "") or settings.openrouter_model).strip()
    return "local-template-v1"


def get_daily_usage_total() -> int:
    today = _today()
    with get_conn() as conn:
        row = conn.execute(
            "SELECT COALESCE(SUM(requests_count), 0) AS total FROM ai_usage WHERE usage_date = ?",
            (today,),
        ).fetchone()
        return int(row["total"]) if row else 0


def is_provider_quota_flagged(provider: str) -> bool:
    today = _today()
    with get_conn() as conn:
        row = conn.execute(
            """
            SELECT MAX(quota_exhausted) AS flagged
            FROM ai_usage
            WHERE provider = ? AND usage_date = ?
            """,
            (provider, today),
        ).fetchone()
        return bool(row and row["flagged"])


def record_usage(
    provider: str,
    model: str,
    estimated_tokens: int = 0,
    exact_tokens: int | None = None,
    quota_exhausted: bool = False,
    last_error: str = "",
) -> None:
    today = _today()
    now = utc_now_iso()
    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO ai_usage(provider, model, usage_date, requests_count, estimated_tokens, exact_tokens, quota_exhausted, last_error, updated_at)
            VALUES (?, ?, ?, 1, ?, ?, ?, ?, ?)
            ON CONFLICT(provider, model, usage_date) DO UPDATE SET
                requests_count = requests_count + 1,
                estimated_tokens = estimated_tokens + excluded.estimated_tokens,
                exact_tokens = COALESCE(exact_tokens, 0) + COALESCE(excluded.exact_tokens, 0),
                quota_exhausted = CASE WHEN excluded.quota_exhausted = 1 THEN 1 ELSE quota_exhausted END,
                last_error = CASE WHEN excluded.last_error != '' THEN excluded.last_error ELSE last_error END,
                updated_at = excluded.updated_at
            """,
            (
                provider,
                model,
                today,
                estimated_tokens,
                exact_tokens,
                1 if quota_exhausted else 0,
                last_error[:300],
                now,
            ),
        )


def estimate_tokens(text: str) -> int:
    return max(1, len(text or "") // 4)


def _call_gemini(prompt: str, api_key: str, model: str, timeout: int = 20) -> tuple[str, int | None]:
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}"
    payload = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"temperature": 0.6, "maxOutputTokens": 900},
    }
    with httpx.Client(timeout=timeout) as client:
        resp = client.post(url, json=payload)
        if resp.status_code == 429:
            raise QuotaExhaustedError("Gemini API quota or rate limit exceeded (HTTP 429).")
        if resp.status_code in (401, 403):
            raise RuntimeError(f"Gemini API authentication failed (HTTP {resp.status_code}). Check your API key.")
        resp.raise_for_status()
        data = resp.json()
        candidates = data.get("candidates") or []
        text = ""
        if candidates:
            parts = ((candidates[0].get("content") or {}).get("parts")) or []
            text = "".join(p.get("text", "") for p in parts).strip()
        usage = data.get("usageMetadata") or {}
        exact = usage.get("totalTokenCount")
        return text, int(exact) if isinstance(exact, int) else None


def _call_openrouter(prompt: str, api_key: str, model: str, timeout: int = 25) -> tuple[str, int | None]:
    url = "https://openrouter.ai/api/v1/chat/completions"
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
        "HTTP-Referer": "http://127.0.0.1:8000",
        "X-Title": "Hiring Bhaiya Job Engine",
    }
    payload = {
        "model": model,
        "messages": [
            {
                "role": "system",
                "content": "You write friendly, clear, helpful LinkedIn posts for Indian students and freshers as Hiring Bhaiya. Never invent salaries, deadlines, or unverified claims.",
            },
            {"role": "user", "content": prompt},
        ],
        "temperature": 0.6,
        "max_tokens": 900,
    }
    with httpx.Client(timeout=timeout) as client:
        resp = client.post(url, headers=headers, json=payload)
        if resp.status_code == 429:
            raise QuotaExhaustedError("OpenRouter API rate limit or quota exceeded (HTTP 429).")
        if resp.status_code in (401, 402, 403):
            raise RuntimeError(f"OpenRouter authentication/credit error (HTTP {resp.status_code}).")
        resp.raise_for_status()
        data = resp.json()
        choices = data.get("choices") or []
        text = ""
        if choices:
            text = ((choices[0].get("message") or {}).get("content") or "").strip()
        usage = data.get("usage") or {}
        exact = usage.get("total_tokens")
        return text, int(exact) if isinstance(exact, int) else None


def generate_text(prompt: str, fallback_text: str) -> AIResponse:
    """Try the configured AI provider, then fallback providers, then local template."""
    preferred = (get_setting("default_ai_provider", "") or settings.default_ai_provider or "template").lower()
    budget = int(get_setting("ai_daily_request_budget", settings.ai_daily_request_budget))
    used_today = get_daily_usage_total()

    if preferred == "template":
        return AIResponse(
            text=fallback_text,
            provider="template",
            model="local-template-v1",
            estimated_tokens=0,
            exact_tokens=0,
        )

    if used_today >= budget:
        return AIResponse(
            text=fallback_text,
            provider="template",
            model="local-template-v1",
            estimated_tokens=0,
            fallback_used=True,
            warning=f"Daily AI request budget reached ({used_today}/{budget}). Used local template instead.",
        )

    order = [preferred] + [p for p in ("gemini", "openrouter") if p != preferred]
    warnings: list[str] = []

    for provider in order:
        api_key = get_effective_key(provider)
        if not api_key:
            continue
        if is_provider_quota_flagged(provider):
            warnings.append(f"{provider.title()} is flagged quota-exhausted today; skipping retries.")
            continue

        model = get_effective_model(provider)
        try:
            if provider == "gemini":
                text, exact = _call_gemini(prompt, api_key, model)
            elif provider == "openrouter":
                text, exact = _call_openrouter(prompt, api_key, model)
            else:
                continue

            if text:
                est = estimate_tokens(prompt) + estimate_tokens(text)
                record_usage(provider, model, estimated_tokens=est, exact_tokens=exact)
                return AIResponse(
                    text=text,
                    provider=provider,
                    model=model,
                    estimated_tokens=est,
                    exact_tokens=exact,
                    fallback_used=(provider != preferred),
                    warning="; ".join(warnings),
                )
        except QuotaExhaustedError as exc:
            record_usage(provider, model, quota_exhausted=True, last_error=str(exc))
            warnings.append(str(exc))
        except Exception as exc:
            record_usage(provider, model, last_error=str(exc))
            warnings.append(f"{provider.title()} error: {exc}")

    return AIResponse(
        text=fallback_text,
        provider="template",
        model="local-template-v1",
        estimated_tokens=0,
        fallback_used=True,
        warning="; ".join(warnings) if warnings else "No AI API key configured. Used local template fallback.",
    )


def get_provider_health() -> dict[str, Any]:
    """Return safe health and usage summary without ever returning API keys."""
    today = _today()
    budget = int(get_setting("ai_daily_request_budget", settings.ai_daily_request_budget))
    preferred = (get_setting("default_ai_provider", "") or settings.default_ai_provider or "template").lower()
    used_today = get_daily_usage_total()

    with get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM ai_usage WHERE usage_date = ? ORDER BY provider, model",
            (today,),
        ).fetchall()
    usage_rows = [dict(r) for r in rows]

    providers = {}
    for p in ("template", "gemini", "openrouter"):
        if p == "template":
            providers[p] = {
                "configured": True,
                "model": "local-template-v1",
                "quota_exhausted_today": False,
                "status": "ready",
            }
        else:
            has_key = bool(get_effective_key(p))
            flagged = is_provider_quota_flagged(p)
            status = "quota_exhausted" if flagged else ("ready" if has_key else "not_configured")
            providers[p] = {
                "configured": has_key,
                "model": get_effective_model(p),
                "quota_exhausted_today": flagged,
                "status": status,
            }

    return {
        "preferred_provider": preferred,
        "daily_budget": budget,
        "requests_used_today": used_today,
        "budget_remaining": max(0, budget - used_today),
        "budget_exceeded": used_today >= budget,
        "providers": providers,
        "usage_today": usage_rows,
    }
