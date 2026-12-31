"""Generate Hiring Bhaiya Reel v2 (1080x1920 H.264 + AAC).

Includes:
- Natural Indian English voiceover (edge-tts, en-IN-PrabhatNeural)
- Subtle upbeat copyright-free background beat synthesized with numpy
- Bold on-screen hook text, dynamic captions, and top progress bar
- Clean fade transitions and Instagram-ready H.264 + AAC encoding
"""

from __future__ import annotations

import asyncio
import subprocess
import sys
import textwrap
import wave
from pathlib import Path

import cv2
import edge_tts
import imageio_ffmpeg
import numpy as np
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.services.graphics import (  # noqa: E402
    NAVY,
    NAVY_LIGHT,
    SUCCESS,
    SUCCESS_BG,
    WHITE,
    YELLOW,
    _load_font,
    _text_size,
)

W, H = 1080, 1920
FPS = 30
VOICE = "en-IN-PrabhatNeural"
SR = 44100


SCENES = [
    {
        "kind": "intro",
        "speech": "Stop scrolling! Here are three verified job openings at Groww in Bengaluru right now.",
        "subtitle": "3 verified openings at Groww right now!",
    },
    {
        "kind": "job",
        "index": 1,
        "total": 3,
        "employer": "Groww",
        "title": "Finance Content Creator",
        "location": "Bengaluru, India",
        "extra": "Full-time  •  Official Greenhouse Board",
        "speech": "First up: Finance Content Creator at Groww in Bengaluru. Full-time role on their official Greenhouse board.",
        "subtitle": "1. Finance Content Creator — Bengaluru",
    },
    {
        "kind": "job",
        "index": 2,
        "total": 3,
        "employer": "Groww",
        "title": "Associate - Enterprise Risk Management",
        "location": "Bengaluru, India",
        "extra": "Check Experience on Official Listing",
        "speech": "Second: Associate, Enterprise Risk Management at Groww, Bengaluru.",
        "subtitle": "2. Associate - Enterprise Risk Management",
    },
    {
        "kind": "job",
        "index": 3,
        "total": 3,
        "employer": "Groww",
        "title": "Assistant Manager - Internal Audit",
        "location": "Bengaluru-VTP, India",
        "extra": "0–2 yrs / Entry-level Friendly",
        "speech": "And third: Assistant Manager, Internal Audit in Bengaluru VTP, great for early-career candidates.",
        "subtitle": "3. Assistant Manager - Internal Audit (0–2 yrs)",
    },
    {
        "kind": "outro",
        "speech": "Comment LINK below for the direct official apply links, and follow Hiring Bhaiya for daily verified jobs!",
        "subtitle": 'Comment "LINK" & follow @hiring_bhaiyaa!',
    },
]


def _draw_chrome(draw: ImageDraw.ImageDraw, progress: float, subtitle: str) -> None:
    # Top progress bar
    draw.rectangle([(0, 0), (W, 18)], fill="#243B6B")
    draw.rectangle([(0, 0), (int(W * max(0.02, min(1.0, progress))), 18)], fill=YELLOW)

    # Bottom caption pill (readable safe zone above IG buttons)
    cap_font = _load_font(40, bold=True)
    lines = textwrap.wrap(subtitle, width=30)[:2]
    box_h = 46 + len(lines) * 54
    by1 = H - 310 - box_h
    by2 = H - 310
    draw.rounded_rectangle([(64, by1), (W - 64, by2)], radius=24, fill="#0D1629", outline=YELLOW, width=3)
    ty = by1 + 22
    for line in lines:
        lw, _ = _text_size(draw, line, cap_font)
        draw.text((W // 2 - lw / 2, ty), line, fill=WHITE, font=cap_font)
        ty += 54


def _render_scene_image(scene: dict, progress: float) -> Image.Image:
    img = Image.new("RGB", (W, H), NAVY)
    draw = ImageDraw.Draw(img)
    cx = W // 2

    if scene["kind"] == "intro":
        draw.rounded_rectangle([(cx - 105, 360), (cx + 105, 540)], radius=32, fill=YELLOW)
        mono = _load_font(108, bold=True)
        mw, mh = _text_size(draw, "HB", mono)
        draw.text((cx - mw / 2, 450 - mh / 2 - 8), "HB", fill=NAVY, font=mono)

        hook = _load_font(86, bold=True)
        for i, line in enumerate(["STOP SCROLLING!", "3 VERIFIED JOBS"]):
            lw, _ = _text_size(draw, line, hook)
            draw.text((cx - lw / 2, 600 + i * 102), line, fill=(YELLOW if i == 1 else WHITE), font=hook)

        pill_f = _load_font(44, bold=True)
        pt = "GROWW  •  BENGALURU"
        pw, ph = _text_size(draw, pt, pill_f)
        draw.rounded_rectangle([(cx - pw / 2 - 48, 860), (cx + pw / 2 + 48, 956)], radius=48, fill=YELLOW)
        draw.text((cx - pw / 2, 908 - ph / 2 - 3), pt, fill=NAVY, font=pill_f)

        sub = _load_font(40, bold=False)
        s = "Direct Official Links  •  Zero Fees"
        sw, _ = _text_size(draw, s, sub)
        draw.text((cx - sw / 2, 1020), s, fill="#CBD5E1", font=sub)

    elif scene["kind"] == "job":
        tag_font = _load_font(36, bold=True)
        draw.text((72, 130), f"JOB {scene['index']} OF {scene['total']}", fill=YELLOW, font=tag_font)
        draw.text((W - 356, 130), "HIRING BHAIYA", fill=WHITE, font=tag_font)

        x1, y1, x2, y2 = 64, 270, W - 64, 1320
        draw.rounded_rectangle([(x1, y1), (x2, y2)], radius=38, fill=WHITE)

        emp_font = _load_font(38, bold=True)
        emp = scene["employer"].upper()
        ew, eh = _text_size(draw, emp, emp_font)
        draw.rounded_rectangle([(x1 + 60, y1 + 68), (x1 + 60 + ew + 56, y1 + 140)], radius=18, fill=YELLOW)
        draw.text((x1 + 88, y1 + 104 - eh / 2 - 2), emp, fill=NAVY, font=emp_font)

        role_font = _load_font(74, bold=True)
        y = y1 + 215
        for line in textwrap.wrap(scene["title"], width=18)[:4]:
            draw.text((x1 + 60, y), line, fill=NAVY, font=role_font)
            y += 92

        meta_y = max(y + 70, y1 + 590)
        lbl = _load_font(28, bold=True)
        val = _load_font(40, bold=False)
        draw.line([(x1 + 60, meta_y - 20), (x2 - 60, meta_y - 20)], fill="#E2E8F0", width=3)
        draw.text((x1 + 60, meta_y), "LOCATION", fill="#64748B", font=lbl)
        draw.text((x1 + 60, meta_y + 40), scene["location"], fill=NAVY, font=val)

        draw.line([(x1 + 60, meta_y + 125), (x2 - 60, meta_y + 125)], fill="#E2E8F0", width=3)
        draw.text((x1 + 60, meta_y + 145), "DETAILS", fill="#64748B", font=lbl)
        draw.text((x1 + 60, meta_y + 185), scene["extra"], fill=NAVY, font=val)

        vfont = _load_font(32, bold=True)
        vt = "Verified Official Source"
        vw, vh = _text_size(draw, vt, vfont)
        draw.rounded_rectangle([(x1 + 60, y2 - 128), (x1 + 60 + vw + 52, y2 - 58)], radius=35, fill=SUCCESS_BG)
        draw.text((x1 + 86, y2 - 93 - vh / 2 - 2), vt, fill=SUCCESS, font=vfont)

    else:
        h1 = _load_font(84, bold=True)
        for i, line in enumerate(["Want the direct", "apply links?"]):
            lw, _ = _text_size(draw, line, h1)
            draw.text((cx - lw / 2, 460 + i * 105), line, fill=WHITE, font=h1)

        pill = _load_font(58, bold=True)
        pt = 'COMMENT "LINK"'
        pw, ph = _text_size(draw, pt, pill)
        draw.rounded_rectangle([(cx - pw / 2 - 64, 760), (cx + pw / 2 + 64, 892)], radius=66, fill=YELLOW)
        draw.text((cx - pw / 2, 826 - ph / 2 - 4), pt, fill=NAVY, font=pill)

        handle = _load_font(50, bold=True)
        ht = "Follow @hiring_bhaiyaa"
        hw, _ = _text_size(draw, ht, handle)
        draw.rounded_rectangle([(cx - hw / 2 - 48, 990), (cx + hw / 2 + 48, 1094)], radius=24, fill=NAVY_LIGHT, outline=YELLOW, width=4)
        draw.text((cx - hw / 2, 1014), ht, fill=YELLOW, font=handle)

        f = _load_font(34, bold=False)
        ft = "Daily verified fresher & early-career jobs"
        fw, _ = _text_size(draw, ft, f)
        draw.text((cx - fw / 2, 1170), ft, fill="#CBD5E1", font=f)

    _draw_chrome(draw, progress, scene["subtitle"])
    return img


async def _synthesize_tts(text: str, mp3_path: Path) -> None:
    comm = edge_tts.Communicate(text, VOICE, rate="+6%")
    await comm.save(str(mp3_path))


def _decode_mp3_to_pcm(ff: str, mp3_path: Path) -> np.ndarray:
    wav_path = mp3_path.with_suffix(".wav")
    subprocess.run(
        [ff, "-y", "-i", str(mp3_path), "-ar", str(SR), "-ac", "1", "-f", "wav", str(wav_path)],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    with wave.open(str(wav_path), "rb") as wf:
        raw = wf.readframes(wf.getnframes())
    samples = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
    return samples


def _make_bg_beat(duration_s: float) -> np.ndarray:
    """Gentle copyright-free upbeat lo-fi synth bed + soft kick pulse."""
    n = int(duration_s * SR)
    t = np.arange(n, dtype=np.float32) / SR
    bpm = 112.0
    beat_period = 60.0 / bpm

    # Soft chord pad progression (Am - F - C - G)
    chords = [
        (220.0, 261.63, 329.63),
        (174.61, 220.0, 261.63),
        (261.63, 329.63, 392.0),
        (196.0, 246.94, 293.66),
    ]
    bar_len = beat_period * 4
    pad = np.zeros(n, dtype=np.float32)
    for i in range(int(np.ceil(duration_s / bar_len))):
        s = int(i * bar_len * SR)
        e = min(n, int((i + 1) * bar_len * SR))
        if e <= s:
            break
        tb = t[s:e] - t[s]
        env = np.minimum(tb / 0.15, 1.0) * np.minimum((bar_len - tb) / 0.2, 1.0)
        c = chords[i % len(chords)]
        pad[s:e] = (
            np.sin(2 * np.pi * c[0] * tb)
            + 0.7 * np.sin(2 * np.pi * c[1] * tb)
            + 0.6 * np.sin(2 * np.pi * c[2] * tb)
        ) * 0.035 * np.maximum(env, 0.0)

    # Soft kick on every beat
    beat_pos = np.mod(t, beat_period)
    kick = np.sin(2 * np.pi * (55.0 + 70.0 * np.exp(-beat_pos * 28.0)) * beat_pos) * np.exp(-beat_pos * 18.0) * 0.09

    # Subtle hi-hat tick on off-beats
    off_pos = np.mod(t + beat_period / 2, beat_period)
    rng = np.random.default_rng(42)
    hat = rng.normal(0.0, 1.0, n).astype(np.float32) * np.exp(-off_pos * 90.0) * 0.015

    bed = pad + kick + hat
    # Fade in/out
    fade = min(int(0.4 * SR), n // 4)
    bed[:fade] *= np.linspace(0, 1, fade, dtype=np.float32)
    bed[-fade:] *= np.linspace(1, 0, fade, dtype=np.float32)
    return bed


def main() -> None:
    ff = imageio_ffmpeg.get_ffmpeg_exe()
    work = ROOT / "data" / "generated" / "reel_v2_tmp"
    work.mkdir(parents=True, exist_ok=True)

    voice_segments: list[np.ndarray] = []
    durations: list[float] = []

    for i, scene in enumerate(SCENES):
        mp3 = work / f"scene_{i}.mp3"
        asyncio.run(_synthesize_tts(scene["speech"], mp3))
        pcm = _decode_mp3_to_pcm(ff, mp3)
        pad_tail = np.zeros(int(0.35 * SR), dtype=np.float32)
        seg = np.concatenate([pcm, pad_tail])
        voice_segments.append(seg)
        durations.append(len(seg) / SR)

    full_voice = np.concatenate(voice_segments)
    total_dur = len(full_voice) / SR
    bed = _make_bg_beat(total_dur)

    # Mix voice clearly on top of subtle background music
    mix = np.clip(full_voice * 0.92 + bed, -0.98, 0.98)
    mix_wav = work / "mix.wav"
    with wave.open(str(mix_wav), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(SR)
        wf.writeframes((mix * 32767.0).astype(np.int16).tobytes())

    # Render frames matching exact audio duration
    raw_mp4 = work / "video_only.mp4"
    writer = cv2.VideoWriter(str(raw_mp4), cv2.VideoWriter_fourcc(*"mp4v"), FPS, (W, H))

    elapsed = 0.0
    for idx, (scene, dur) in enumerate(zip(SCENES, durations)):
        n_frames = max(1, int(round(dur * FPS)))
        base_img = _render_scene_image(scene, (elapsed + dur * 0.5) / total_dur)
        bgr = cv2.cvtColor(np.array(base_img), cv2.COLOR_RGB2BGR)
        fade_in = min(8, n_frames // 4)
        for f in range(n_frames):
            # Subtle progress bar update isn't heavy: draw crisp frame
            if f < fade_in and idx > 0:
                alpha = (f + 1) / (fade_in + 1)
                frame = (bgr.astype(np.float32) * alpha + prev_bgr.astype(np.float32) * (1.0 - alpha)).astype(np.uint8)
            else:
                frame = bgr
            writer.write(frame)
        prev_bgr = bgr
        elapsed += dur
    writer.release()

    final_mp4 = ROOT / "data" / "generated" / "hiring-bhaiya-groww-reel-v2.mp4"
    subprocess.run(
        [
            ff, "-y",
            "-i", str(raw_mp4),
            "-i", str(mix_wav),
            "-c:v", "libx264", "-pix_fmt", "yuv420p", "-preset", "fast", "-crf", "22",
            "-c:a", "aac", "-b:a", "128k",
            "-movflags", "+faststart", "-shortest",
            str(final_mp4),
        ],
        check=True,
    )
    print(f"Generated Reel v2: {final_mp4} ({final_mp4.stat().st_size} bytes, {total_dur:.2f}s)")


if __name__ == "__main__":
    main()
