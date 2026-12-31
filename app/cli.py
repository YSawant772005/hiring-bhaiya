"""Headless CLI entrypoint for Hiring Bhaiya cloud automation & state management."""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path
from typing import Any

import httpx

from app.config import DEFAULT_LOCATIONS, settings
from app.database import get_conn, init_db, recover_interrupted_runs, set_setting
from app.services.content import ensure_draft_graphic
from app.services.pipeline import run_daily_pipeline
from app.services.state_sync import (
    export_state_dict,
    import_state_dict,
    pull_state_from_gist,
    push_state_to_gist,
)

TERMINAL_RUN_STATUSES = {"completed", "partial", "failed", "interrupted"}


def _format_run_markdown(run: dict[str, Any]) -> str:
    errors = run.get("errors")
    if errors is None:
        try:
            errors = json.loads(run.get("errors_json") or "[]")
        except Exception:
            errors = []

    lines = [
        f"## Hiring Bhaiya Run `{run.get('run_id', 'unknown')}`",
        "",
        f"- **Status:** `{run.get('status', 'unknown')}`",
        f"- **Discovered:** {run.get('records_discovered', 0)}",
        f"- **Verified:** {run.get('records_verified', 0)}",
        f"- **Duplicates skipped/updated:** {run.get('records_duplicates', 0)}",
        f"- **New drafts created:** {run.get('records_drafts_created', 0)}",
        f"- **Summary:** {run.get('summary', '')}",
    ]
    if errors:
        lines.append("")
        lines.append("### Warnings / Errors")
        for err in errors[:10]:
            lines.append(f"- {err}")
    return "\n".join(lines)


def _cmd_daily_run(args: argparse.Namespace) -> int:
    init_db()
    recover_interrupted_runs()
    pull_state_from_gist()

    if args.provider:
        set_setting("default_ai_provider", args.provider)
        settings.default_ai_provider = args.provider

    locations = DEFAULT_LOCATIONS if args.locations == "india" else []
    run = run_daily_pipeline(
        categories=[],
        locations=locations,
        experience="0-2 years",
        include_sample=not args.no_sample,
        verify_links=args.verify_links,
        generate_drafts=True,
        max_drafts=args.max_drafts,
    )

    if run.get("status") in {"completed", "partial"}:
        push_state_to_gist()

    summary_md = _format_run_markdown(run)
    print(summary_md)

    if args.export_dir:
        export_dir = Path(args.export_dir)
        export_dir.mkdir(parents=True, exist_ok=True)
        (export_dir / "run_summary.md").write_text(summary_md + "\n", encoding="utf-8")

        with get_conn() as conn:
            draft_rows = [
                dict(r)
                for r in conn.execute(
                    "SELECT * FROM content_drafts ORDER BY created_at DESC, id DESC LIMIT 25"
                ).fetchall()
            ]
        for d in draft_rows:
            ensure_draft_graphic(d)

        export_payload = {
            "run": run,
            "drafts": draft_rows,
        }
        (export_dir / "drafts_export.json").write_text(
            json.dumps(export_payload, indent=2),
            encoding="utf-8",
        )

    return 1 if run.get("status") in {"failed", "interrupted"} else 0


def _cmd_trigger_cloud(args: argparse.Namespace) -> int:
    base_url = (args.url or os.getenv("DASHBOARD_URL", "")).strip().rstrip("/")
    if not base_url:
        print("Error: DASHBOARD_URL is not configured.", file=sys.stderr)
        return 1

    token = (os.getenv("AUTOMATION_API_TOKEN", "") or settings.automation_api_token or "").strip()
    headers: dict[str, str] = {}
    if token:
        headers["Authorization"] = f"Bearer {token}"
        headers["X-Automation-Token"] = token

    overall_deadline = time.monotonic() + max(10, args.timeout)
    health_deadline = min(overall_deadline, time.monotonic() + 120.0)
    backoff = 2.0

    with httpx.Client(timeout=20.0, follow_redirects=True) as client:
        # 1. Wake up free-tier container via /api/health
        healthy = False
        while time.monotonic() < health_deadline:
            try:
                resp = client.get(f"{base_url}/api/health")
                if resp.status_code == 200:
                    healthy = True
                    break
            except httpx.HTTPError:
                pass
            remaining = health_deadline - time.monotonic()
            if remaining <= 0:
                break
            time.sleep(min(backoff, remaining))
            backoff = min(backoff * 1.5, 15.0)

        if not healthy:
            print(f"Error: Cloud dashboard at {base_url} did not become healthy within 120s.", file=sys.stderr)
            return 1

        # 2. Start non-blocking pipeline run
        payload = {
            "categories": [],
            "locations": DEFAULT_LOCATIONS if args.locations == "india" else [],
            "experience": "0-2 years",
            "include_sample": bool(args.include_sample),
            "verify_links": not args.no_verify_links,
            "generate_drafts": True,
            "max_drafts": args.max_drafts,
        }
        try:
            start_resp = client.post(f"{base_url}/api/runs/start", headers=headers, json=payload)
            if start_resp.status_code not in (200, 202):
                print(
                    f"Error: POST /api/runs/start returned HTTP {start_resp.status_code}: {start_resp.text}",
                    file=sys.stderr,
                )
                return 1
            start_data = start_resp.json()
            run_data = start_data.get("run") or {}
            run_id = run_data.get("run_id")
            if not run_id:
                print(f"Error: Missing run_id in /api/runs/start response: {start_data}", file=sys.stderr)
                return 1
        except httpx.HTTPError as exc:
            print(f"Error starting cloud run: {exc}", file=sys.stderr)
            return 1

        # 3. Poll until terminal status or timeout
        final_run = run_data
        poll_interval = 3.0
        while time.monotonic() < overall_deadline:
            if final_run.get("status") in TERMINAL_RUN_STATUSES:
                break
            time.sleep(min(poll_interval, max(0.1, overall_deadline - time.monotonic())))
            try:
                poll_resp = client.get(f"{base_url}/api/runs/{run_id}", headers=headers)
                if poll_resp.status_code == 200:
                    final_run = poll_resp.json()
                    if final_run.get("status") in TERMINAL_RUN_STATUSES:
                        break
                elif poll_resp.status_code in (401, 403, 404):
                    print(
                        f"Error polling run {run_id}: HTTP {poll_resp.status_code} {poll_resp.text}",
                        file=sys.stderr,
                    )
                    return 1
            except httpx.HTTPError:
                # Transient error while polling; keep retrying until deadline
                pass

    summary_md = _format_run_markdown(final_run)
    print(summary_md)

    status = final_run.get("status")
    if status not in TERMINAL_RUN_STATUSES:
        print(f"Error: Timed out after {args.timeout}s waiting for run {run_id} (last status={status}).", file=sys.stderr)
        return 1
    return 1 if status in {"failed", "interrupted"} else 0


def _cmd_export_state(args: argparse.Namespace) -> int:
    init_db()
    payload = export_state_dict()
    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    print(
        f"Exported state to {out_path} "
        f"(sources={len(payload['job_sources'])}, jobs={len(payload['jobs'])}, "
        f"drafts={len(payload['content_drafts'])}, runs={len(payload['runs'])})."
    )
    return 0


def _cmd_import_state(args: argparse.Namespace) -> int:
    init_db()
    in_path = Path(args.in_path)
    if not in_path.exists():
        print(f"Error: Input file not found: {in_path}", file=sys.stderr)
        return 1
    payload = json.loads(in_path.read_text(encoding="utf-8"))
    counts = import_state_dict(payload)
    print(f"Imported state from {in_path}: {json.dumps(counts)}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m app.cli",
        description="Hiring Bhaiya headless automation and state sync CLI.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_daily = sub.add_parser("daily-run", help="Run the discovery, verification, and drafting pipeline locally/in CI.")
    p_daily.add_argument("--locations", choices=["india", "all"], default="india")
    p_daily.add_argument("--no-sample", action="store_true", help="Exclude offline sample demo feed.")
    p_daily.add_argument("--verify-links", action="store_true", help="Verify application URLs via HTTP HEAD/GET.")
    p_daily.add_argument("--max-drafts", type=int, default=5, help="Maximum new drafts to generate.")
    p_daily.add_argument("--provider", choices=["template", "gemini", "openrouter"], default=None)
    p_daily.add_argument("--export-dir", type=Path, default=None, help="Directory to write run_summary.md and drafts_export.json.")
    p_daily.set_defaults(func=_cmd_daily_run)

    p_cloud = sub.add_parser("trigger-cloud", help="Wake deployed cloud dashboard and trigger/poll a background run.")
    p_cloud.add_argument("--timeout", type=int, default=600, help="Total polling timeout in seconds.")
    p_cloud.add_argument("--url", default="", help="Override DASHBOARD_URL.")
    p_cloud.add_argument("--locations", choices=["india", "all"], default="india")
    p_cloud.add_argument("--include-sample", action="store_true", help="Include offline sample demo feed.")
    p_cloud.add_argument("--no-verify-links", action="store_true", help="Skip live link checks.")
    p_cloud.add_argument("--max-drafts", type=int, default=5)
    p_cloud.set_defaults(func=_cmd_trigger_cloud)

    p_export = sub.add_parser("export-state", help="Export database state snapshot to a JSON file.")
    p_export.add_argument("--out", required=True, type=Path, help="Output JSON path.")
    p_export.set_defaults(func=_cmd_export_state)

    p_import = sub.add_parser("import-state", help="Import database state snapshot from a JSON file.")
    p_import.add_argument("--in", dest="in_path", required=True, type=Path, help="Input JSON path.")
    p_import.set_defaults(func=_cmd_import_state)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    sys.exit(main())
