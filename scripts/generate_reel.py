"""Generate a clean 1080x1920 vertical Instagram Reel MP4 for Hiring Bhaiya.

Uses only Pillow + OpenCV (zero paid APIs, zero unlicensed stock footage).
"""

from __future__ import annotations

import sys
import textwrap
from pathlib import Path

import cv2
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


def _make_intro_slide() -> Image.Image:
    img = Image.new("RGB", (W, H), NAVY)
    draw = ImageDraw.Draw(img)
    draw.rectangle([(0, 0), (W, 28)], fill=YELLOW)
    draw.rectangle([(0, H - 28), (W, H)], fill=YELLOW)

    # Top badge
    cx = W // 2
    draw.rounded_rectangle([(cx - 110, 420), (cx + 110, 610)], radius=32, fill=YELLOW)
    mono = _load_font(112, bold=True)
    mw, mh = _text_size(draw, "HB", mono)
    draw.text((cx - mw / 2, 515 - mh / 2 - 8), "HB", fill=NAVY, font=mono)

    brand = _load_font(84, bold=True)
    t1 = "HIRING BHAIYA"
    w1, _ = _text_size(draw, t1, brand)
    draw.text((cx - w1 / 2, 680), t1, fill=WHITE, font=brand)

    pill_font = _load_font(40, bold=True)
    pt = "3 VERIFIED JOBS OPEN NOW"
    pw, ph = _text_size(draw, pt, pill_font)
    draw.rounded_rectangle([(cx - pw / 2 - 48, 840), (cx + pw / 2 + 48, 932)], radius=46, fill=YELLOW)
    draw.text((cx - pw / 2, 886 - ph / 2 - 3), pt, fill=NAVY, font=pill_font)

    sub = _load_font(46, bold=False)
    s1 = "Groww  •  Bengaluru, India"
    sw, _ = _text_size(draw, s1, sub)
    draw.text((cx - sw / 2, 1020), s1, fill="#CBD5E1", font=sub)

    foot = _load_font(36, bold=True)
    f1 = "Direct Official Career Links  •  Zero Fees"
    fw, _ = _text_size(draw, f1, foot)
    draw.text((cx - fw / 2, 1520), f1, fill=YELLOW, font=foot)
    return img


def _make_job_slide(index: int, total: int, employer: str, title: str, location: str, extra: str) -> Image.Image:
    img = Image.new("RGB", (W, H), NAVY)
    draw = ImageDraw.Draw(img)
    draw.rectangle([(0, 0), (W, 24)], fill=YELLOW)

    # Top bar
    tag_font = _load_font(34, bold=True)
    draw.text((76, 170), f"JOB {index} OF {total}", fill=YELLOW, font=tag_font)
    brand_font = _load_font(34, bold=True)
    draw.text((W - 350, 170), "HIRING BHAIYA", fill=WHITE, font=brand_font)

    # Center white card
    cx1, cy1, cx2, cy2 = 68, 340, W - 68, 1460
    draw.rounded_rectangle([(cx1, cy1), (cx2, cy2)], radius=40, fill=WHITE)

    emp_font = _load_font(38, bold=True)
    ew, eh = _text_size(draw, employer.upper(), emp_font)
    draw.rounded_rectangle([(cx1 + 64, cy1 + 76), (cx1 + 64 + ew + 56, cy1 + 150)], radius=20, fill=YELLOW)
    draw.text((cx1 + 92, cy1 + 113 - eh / 2 - 2), employer.upper(), fill=NAVY, font=emp_font)

    role_font = _load_font(76, bold=True)
    y = cy1 + 240
    for line in textwrap.wrap(title, width=18)[:4]:
        draw.text((cx1 + 64, y), line, fill=NAVY, font=role_font)
        y += 96

    meta_y = max(y + 90, cy1 + 640)
    lbl = _load_font(28, bold=True)
    val = _load_font(42, bold=False)

    draw.line([(cx1 + 64, meta_y - 24), (cx2 - 64, meta_y - 24)], fill="#E2E8F0", width=3)
    draw.text((cx1 + 64, meta_y), "LOCATION", fill="#64748B", font=lbl)
    draw.text((cx1 + 64, meta_y + 42), location, fill=NAVY, font=val)

    draw.line([(cx1 + 64, meta_y + 132), (cx2 - 64, meta_y + 132)], fill="#E2E8F0", width=3)
    draw.text((cx1 + 64, meta_y + 156), "DETAILS", fill="#64748B", font=lbl)
    draw.text((cx1 + 64, meta_y + 198), extra, fill=NAVY, font=val)

    vfont = _load_font(32, bold=True)
    vt = "Verified Official Greenhouse Source"
    vw, vh = _text_size(draw, vt, vfont)
    draw.rounded_rectangle([(cx1 + 64, cy2 - 140), (cx1 + 64 + vw + 56, cy2 - 66)], radius=37, fill=SUCCESS_BG)
    draw.text((cx1 + 92, cy2 - 103 - vh / 2 - 2), vt, fill=SUCCESS, font=vfont)

    foot = _load_font(36, bold=False)
    ft = "Apply link in caption & Story Link Sticker"
    fw, _ = _text_size(draw, ft, foot)
    draw.text((W // 2 - fw / 2, 1600), ft, fill="#CBD5E1", font=foot)
    return img


def _make_outro_slide() -> Image.Image:
    img = Image.new("RGB", (W, H), NAVY)
    draw = ImageDraw.Draw(img)
    draw.rectangle([(0, 0), (W, 28)], fill=YELLOW)
    draw.rectangle([(0, H - 28), (W, H)], fill=YELLOW)

    cx = W // 2
    h1 = _load_font(78, bold=True)
    for i, line in enumerate(["Want the direct", "apply links?"]):
        lw, _ = _text_size(draw, line, h1)
        draw.text((cx - lw / 2, 540 + i * 100), line, fill=WHITE, font=h1)

    pill = _load_font(54, bold=True)
    pt = 'COMMENT "LINK"'
    pw, ph = _text_size(draw, pt, pill)
    draw.rounded_rectangle([(cx - pw / 2 - 64, 830), (cx + pw / 2 + 64, 960)], radius=65, fill=YELLOW)
    draw.text((cx - pw / 2, 895 - ph / 2 - 4), pt, fill=NAVY, font=pill)

    sub = _load_font(42, bold=False)
    s1 = "or check Story Link Sticker & Caption!"
    sw, _ = _text_size(draw, s1, sub)
    draw.text((cx - sw / 2, 1020), s1, fill="#E2E8F0", font=sub)

    handle = _load_font(48, bold=True)
    ht = "Follow @hiring_bhaiyaa"
    hw, _ = _text_size(draw, ht, handle)
    draw.rounded_rectangle([(cx - hw / 2 - 48, 1280), (cx + hw / 2 + 48, 1380)], radius=24, fill=NAVY_LIGHT, outline=YELLOW, width=4)
    draw.text((cx - hw / 2, 1304), ht, fill=YELLOW, font=handle)

    f = _load_font(32, bold=False)
    ft = "Daily verified fresher & early-career jobs • Zero fees"
    fw, _ = _text_size(draw, ft, f)
    draw.text((cx - fw / 2, 1480), ft, fill="#CBD5E1", font=f)
    return img


def build_reel(output_path: Path) -> Path:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    slides = [
        _make_intro_slide(),
        _make_job_slide(1, 3, "Groww", "Finance Content Creator", "Bengaluru, India", "Full-time • Check Listing"),
        _make_job_slide(2, 3, "Groww", "Associate - Enterprise Risk Management", "Bengaluru, India", "Check Experience on Listing"),
        _make_job_slide(3, 3, "Groww", "Assistant Manager - Internal Audit", "Bengaluru-VTP, India", "0–2 yrs / Entry-level"),
        _make_outro_slide(),
    ]
    frames = [cv2.cvtColor(np.array(s), cv2.COLOR_RGB2BGR) for s in slides]

    fourcc = cv2.VideoWriter_fourcc(*"mp4v")
    writer = cv2.VideoWriter(str(output_path), fourcc, FPS, (W, H))

    hold_frames = int(FPS * 2.5)
    fade_frames = int(FPS * 0.4)

    for idx, frame in enumerate(frames):
        for _ in range(hold_frames):
            writer.write(frame)
        if idx < len(frames) - 1:
            nxt = frames[idx + 1]
            for f in range(fade_frames):
                alpha = (f + 1) / (fade_frames + 1)
                blended = cv2.addWeighted(frame, 1.0 - alpha, nxt, alpha, 0)
                writer.write(blended)

    writer.release()
    return output_path


if __name__ == "__main__":
    out = build_reel(ROOT / "data" / "generated" / "hiring-bhaiya-groww-reel.mp4")
    print(f"Generated Reel: {out} ({out.stat().st_size} bytes)")
