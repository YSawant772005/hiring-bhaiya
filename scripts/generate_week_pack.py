"""Batch-generate a 7-day Software Engineering Reel & Post pack for Hiring Bhaiya.

Queries real, confirmed, active Software Engineering roles from SQLite,
groups them into 14 slots (Afternoon & Evening IST for 7 days), and outputs:
- 14 vertical H.264+AAC Reels with Indian English voiceover & background beat
- 14 matching 1080x1080 PNG job cards
- SCHEDULE.md with exact IST times, captions, official links, and pinned comments
"""

from __future__ import annotations

import asyncio
import shutil
import sqlite3
import subprocess
import sys
import wave
from datetime import datetime, timedelta
from pathlib import Path

import cv2
import imageio_ffmpeg
import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.services.graphics import generate_job_post_card  # noqa: E402
from scripts.generate_reel_v2 import (  # noqa: E402
    FPS,
    H,
    SR,
    W,
    _decode_mp3_to_pcm,
    _make_bg_beat,
    _render_scene_image,
    _synthesize_tts,
)

DB_PATH = ROOT / "data" / "hiring_bhaiya.db"
OUT_DIR = ROOT / "data" / "week_pack"

SWE_KEYWORDS = (
    "software",
    "engineer",
    "developer",
    "backend",
    "frontend",
    "full stack",
    "fullstack",
    "sde",
    "swe",
    "devops",
    "platform",
    "mobile",
    "android",
    "ios",
    "python",
    "java",
    "golang",
    "react",
    "node",
)


def fetch_swe_jobs(limit: int = 42) -> list[dict]:
    conn = sqlite3.connect(str(DB_PATH))
    conn.row_factory = sqlite3.Row
    rows = conn.execute(
        """
        SELECT id, employer_name, title, location, work_arrangement, experience_requirement,
               employment_type, original_url, source_name, category
        FROM jobs
        WHERE verification_status = 'confirmed'
          AND listing_status = 'active'
        ORDER BY id DESC
        """
    ).fetchall()
    conn.close()

    swe = []
    seen_urls = set()
    for r in rows:
        d = dict(r)
        t = (d["title"] or "").lower()
        if any(k in t for k in SWE_KEYWORDS) and d["original_url"] not in seen_urls:
            seen_urls.add(d["original_url"])
            swe.append(d)
    return swe[:limit]


def render_reel_from_jobs(jobs: list[dict], output_mp4: Path, ff: str, tmp_dir: Path, label: str) -> float:
    employers = sorted({j["employer_name"] for j in jobs})
    emp_line = " • ".join(employers[:2]) if employers else "Verified Employers"
    scenes = [
        {
            "kind": "intro",
            "speech": f"Stop scrolling! Here are {len(jobs)} verified software engineering roles open right now.",
            "subtitle": f"{len(jobs)} verified SWE roles open now!",
        }
    ]
    for idx, j in enumerate(jobs, start=1):
        exp = j["experience_requirement"] if j["experience_requirement"] != "Unspecified" else "Check Listing"
        emp_type = j["employment_type"] if j["employment_type"] != "Unspecified" else "Full-time"
        loc = (j["location"] or "India")[:32]
        scenes.append(
            {
                "kind": "job",
                "index": idx,
                "total": len(jobs),
                "employer": j["employer_name"],
                "title": j["title"],
                "location": loc,
                "extra": f"{emp_type}  •  {exp}"[:36],
                "speech": f"Role {idx}: {j['title']} at {j['employer_name']}, {loc}.",
                "subtitle": f"{idx}. {j['title'][:36]} — {j['employer_name']}",
            }
        )
    scenes.append(
        {
            "kind": "outro",
            "speech": "All official apply links are right in the caption and pinned comment. Follow Hiring Bhaiya for daily software jobs!",
            "subtitle": "Links in caption • Follow @hiring_bhaiyaa",
        }
    )

    voice_segments = []
    durations = []
    for i, sc in enumerate(scenes):
        mp3 = tmp_dir / f"{label}_s{i}.mp3"
        if not mp3.exists() or mp3.stat().st_size == 0:
            last_err = None
            for attempt in range(3):
                try:
                    asyncio.run(_synthesize_tts(sc["speech"], mp3))
                    break
                except Exception as exc:
                    last_err = exc
                    import time as _time
                    _time.sleep(2 * (attempt + 1))
            if not mp3.exists() or mp3.stat().st_size == 0:
                from gtts import gTTS
                gTTS(text=sc["speech"], lang="en", tld="co.in").save(str(mp3))
        pcm = _decode_mp3_to_pcm(ff, mp3)
        seg = np.concatenate([pcm, np.zeros(int(0.28 * SR), dtype=np.float32)])
        voice_segments.append(seg)
        durations.append(len(seg) / SR)

    full_voice = np.concatenate(voice_segments)
    total_dur = len(full_voice) / SR
    bed = _make_bg_beat(total_dur)
    n = min(len(full_voice), len(bed))
    mix = np.clip(full_voice[:n] * 0.92 + bed[:n], -0.98, 0.98)

    mix_wav = tmp_dir / f"{label}_mix.wav"
    with wave.open(str(mix_wav), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(SR)
        wf.writeframes((mix * 32767.0).astype(np.int16).tobytes())

    raw_mp4 = tmp_dir / f"{label}_raw.mp4"
    writer = cv2.VideoWriter(str(raw_mp4), cv2.VideoWriter_fourcc(*"mp4v"), FPS, (W, H))

    elapsed = 0.0
    prev_bgr = None
    for idx, (sc, dur) in enumerate(zip(scenes, durations)):
        n_frames = max(1, int(round(dur * FPS)))
        base_img = _render_scene_image(sc, (elapsed + dur * 0.5) / total_dur)
        bgr = cv2.cvtColor(np.array(base_img), cv2.COLOR_RGB2BGR)
        fade_in = min(6, n_frames // 4)
        for f in range(n_frames):
            if f < fade_in and prev_bgr is not None:
                alpha = (f + 1) / (fade_in + 1)
                frame = (bgr.astype(np.float32) * alpha + prev_bgr.astype(np.float32) * (1.0 - alpha)).astype(np.uint8)
            else:
                frame = bgr
            writer.write(frame)
        prev_bgr = bgr
        elapsed += dur
    writer.release()

    subprocess.run(
        [
            ff, "-y",
            "-i", str(raw_mp4),
            "-i", str(mix_wav),
            "-c:v", "libx264", "-pix_fmt", "yuv420p", "-preset", "veryfast", "-crf", "24",
            "-c:a", "aac", "-b:a", "128k",
            "-movflags", "+faststart", "-shortest",
            str(output_mp4),
        ],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    return total_dur


def main() -> None:
    jobs = fetch_swe_jobs(42)
    print(f"Found {len(jobs)} confirmed active Software Engineering roles in DB.")
    if not jobs:
        raise SystemExit("No SWE roles found in DB.")

    # Support optional --count for quick smoke run or full 14-slot 7-day pack
    max_slots = 14
    if "--slots" in sys.argv:
        max_slots = int(sys.argv[sys.argv.index("--slots") + 1])

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    tmp_dir = OUT_DIR / "_tmp"
    tmp_dir.mkdir(parents=True, exist_ok=True)
    ff = imageio_ffmpeg.get_ffmpeg_exe()

    start_date = datetime.now() + timedelta(days=1)
    slot_times = [("afternoon", "01:30 PM IST"), ("evening", "07:00 PM IST")]

    md_lines = [
        "# Hiring Bhaiya — 7-Day Software Engineering Instagram Pack",
        "",
        "Upload and schedule each slot in **Meta Business Suite** (`https://business.facebook.com/`, free after switching `@hiring_bhaiyaa` to a Creator/Business account and linking a Facebook Page).",
        "",
    ]

    jobs_per_reel = 3
    slot_num = 0
    for day in range(7):
        dt = (start_date + timedelta(days=day)).strftime("%Y-%m-%d (%a)")
        for slot_name, time_str in slot_times:
            if slot_num >= max_slots:
                break
            start_idx = (slot_num * jobs_per_reel) % len(jobs)
            batch = [jobs[(start_idx + k) % len(jobs)] for k in range(min(jobs_per_reel, len(jobs)))]
            label = f"day{day + 1}_{slot_name}"
            reel_path = OUT_DIR / f"{label}_reel.mp4"
            card_path = OUT_DIR / f"{label}_post.png"

            lead = batch[0]
            if reel_path.exists() and card_path.exists() and reel_path.stat().st_size > 100_000:
                dur = 34.0
                print(f"Skipping existing {label}: {reel_path.name} + {card_path.name}")
            else:
                generate_job_post_card(
                    card_path,
                    role_title=lead["title"],
                    employer=lead["employer_name"],
                    location=(lead["location"] or "India")[:28],
                    experience=(lead["experience_requirement"] if lead["experience_requirement"] != "Unspecified" else "Check Listing")[:28],
                    employment_type=(lead["employment_type"] if lead["employment_type"] != "Unspecified" else "Full-time")[:28],
                    work_mode=(lead["work_arrangement"] if lead["work_arrangement"] != "Unspecified" else "Check Listing")[:28],
                    verification_label="Verified Source",
                )
                dur = render_reel_from_jobs(batch, reel_path, ff, tmp_dir, label)
                print(f"Created {label}: {reel_path.name} ({dur:.1f}s) + {card_path.name}")

            role_list = "\n".join(f"{i}. {j['title']} — {j['employer_name']} ({j['location']})" for i, j in enumerate(batch, 1))
            link_list = "\n".join(f"{i}. {j['original_url']}" for i, j in enumerate(batch, 1))

            md_lines += [
                f"## Day {day + 1} — {dt} • {time_str} ({slot_name.title()})",
                f"- **Reel (9:16 H.264 + AAC voiceover):** `{reel_path.name}` ({dur:.1f}s)",
                f"- **Post Card (1080×1080):** `{card_path.name}`",
                "",
                "**Caption:**",
                "```text",
                "Verified Software Engineering roles open right now!",
                "",
                role_list,
                "",
                "Official employer apply links (zero fees):",
                link_list,
                "",
                "Follow @hiring_bhaiyaa for daily verified software & tech jobs!",
                "",
                "#HiringBhaiya #SoftwareEngineer #SWEJobsIndia #FreshersIndia #TechJobsIndia #CodingJobs #EarlyCareer #BengaluruJobs",
                "```",
                "",
                "**Pinned Comment (copy-paste after posting):**",
                "```text",
                "Direct Official Apply Links:",
                link_list,
                "```",
                "",
                "---",
                "",
            ]
            slot_num += 1

    shutil.rmtree(tmp_dir, ignore_errors=True)
    sched_path = OUT_DIR / "SCHEDULE.md"
    sched_path.write_text("\n".join(md_lines), encoding="utf-8")
    print(f"Wrote schedule: {sched_path}")


if __name__ == "__main__":
    main()
