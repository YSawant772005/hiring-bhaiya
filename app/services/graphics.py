"""Branded graphic generator for Hiring Bhaiya using Pillow.

Uses only original geometric vector shapes and system fonts (with built-in
fallback) — zero unlicensed third-party images.

Brand palette:
- Navy:       #14213D
- Yellow:     #FFD43B
- White:      #FFFFFF
- Light Grey: #F4F6FA
- Slate Text: #4A5568
"""

from __future__ import annotations

import os
import textwrap
from pathlib import Path
from typing import Optional

from PIL import Image, ImageDraw, ImageFont

NAVY = "#14213D"
NAVY_LIGHT = "#1F325C"
YELLOW = "#FFD43B"
YELLOW_DARK = "#E0B41F"
WHITE = "#FFFFFF"
LIGHT_GREY = "#F4F6FA"
SLATE = "#4A5568"
MUTED = "#718096"
SUCCESS = "#1B7A4A"
SUCCESS_BG = "#E6F4EC"


def _load_font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    """Load a clean sans-serif font on Ubuntu Linux, Windows, or macOS."""
    candidates_bold = [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
        "/usr/share/fonts/truetype/ubuntu/Ubuntu-B.ttf",
        "C:/Windows/Fonts/segoeuib.ttf",
        "C:/Windows/Fonts/arialbd.ttf",
        "C:/Windows/Fonts/calibrib.ttf",
        "/System/Library/Fonts/Helvetica.ttc",
    ]
    candidates_regular = [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
        "/usr/share/fonts/truetype/ubuntu/Ubuntu-R.ttf",
        "C:/Windows/Fonts/segoeui.ttf",
        "C:/Windows/Fonts/arial.ttf",
        "C:/Windows/Fonts/calibri.ttf",
        "/System/Library/Fonts/Helvetica.ttc",
    ]
    for path in (candidates_bold if bold else candidates_regular):
        if os.path.exists(path):
            try:
                return ImageFont.truetype(path, size=size)
            except OSError:
                continue
    return ImageFont.load_default()


def _text_size(draw: ImageDraw.ImageDraw, text: str, font) -> tuple[int, int]:
    bbox = draw.textbbox((0, 0), text, font=font)
    return bbox[2] - bbox[0], bbox[3] - bbox[1]


def generate_logo(output_path: Path, size: int = 800) -> Path:
    """Generate square Hiring Bhaiya logo with readable wordmark and badge."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    img = Image.new("RGB", (size, size), NAVY)
    draw = ImageDraw.Draw(img)

    # Subtle diagonal corner accents
    draw.polygon([(size - 190, 0), (size, 0), (size, 190)], fill=NAVY_LIGHT)
    draw.polygon([(0, size - 160), (0, size), (160, size)], fill=NAVY_LIGHT)

    # Outer yellow border accent bar at bottom
    draw.rectangle([(0, size - 24), (size, size)], fill=YELLOW)

    # Central rounded badge ("HB" briefcase-inspired monogram)
    cx = size // 2
    badge_w, badge_h = 260, 210
    bx1, by1 = cx - badge_w // 2, 145
    bx2, by2 = bx1 + badge_w, by1 + badge_h

    # Briefcase handle
    draw.rounded_rectangle(
        [(cx - 56, by1 - 36), (cx + 56, by1 + 14)],
        radius=18,
        outline=YELLOW,
        width=18,
    )
    # Main badge
    draw.rounded_rectangle([(bx1, by1), (bx2, by2)], radius=34, fill=YELLOW)
    # Monogram
    mono_font = _load_font(124, bold=True)
    mw, mh = _text_size(draw, "HB", mono_font)
    draw.text((cx - mw / 2, by1 + (badge_h - mh) / 2 - 12), "HB", fill=NAVY, font=mono_font)

    # Wordmark: HIRING BHAIYA
    title_font = _load_font(86, bold=True)
    t1 = "HIRING"
    t2 = "BHAIYA"
    w1, h1 = _text_size(draw, t1, title_font)
    w2, h2 = _text_size(draw, t2, title_font)
    draw.text((cx - w1 / 2, 415), t1, fill=WHITE, font=title_font)
    draw.text((cx - w2 / 2, 505), t2, fill=YELLOW, font=title_font)

    # Short tagline
    sub_font = _load_font(30, bold=False)
    sub = "JOBS  •  INTERNSHIPS  •  FRESHERS"
    sw, _ = _text_size(draw, sub, sub_font)
    draw.text((cx - sw / 2, 635), sub, fill="#CBD5E1", font=sub_font)

    # Crisp divider bar
    draw.rounded_rectangle([(cx - 120, 610), (cx + 120, 617)], radius=3, fill=YELLOW)

    img.save(output_path, "PNG")
    return output_path


def generate_cover_banner(output_path: Path, width: int = 2256, height: int = 382) -> Path:
    """Generate LinkedIn Company Page cover banner (2x recommended 1128x191)."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    img = Image.new("RGB", (width, height), NAVY)
    draw = ImageDraw.Draw(img)

    # Left yellow accent stripe
    draw.rectangle([(0, 0), (24, height)], fill=YELLOW)

    # Subtle geometric decoration on right side (safe from LinkedIn logo overlay on left)
    draw.polygon(
        [(width - 520, 0), (width, 0), (width, height), (width - 680, height)],
        fill=NAVY_LIGHT,
    )
    draw.polygon(
        [(width - 280, 0), (width - 140, 0), (width - 300, height), (width - 440, height)],
        fill="#243B6B",
    )
    # Yellow accent dots/bars on right
    draw.rounded_rectangle([(width - 220, 92), (width - 90, 110)], radius=9, fill=YELLOW)
    draw.rounded_rectangle([(width - 170, 134), (width - 90, 150)], radius=8, fill=WHITE)
    draw.rounded_rectangle([(width - 240, 174), (width - 90, 190)], radius=8, fill=YELLOW_DARK)

    # Keep text centered-right so LinkedIn's bottom-left logo thumbnail never overlaps text
    tx = 320

    brand_font = _load_font(86, bold=True)
    draw.text((tx, 62), "HIRING ", fill=WHITE, font=brand_font)
    hw, _ = _text_size(draw, "HIRING ", brand_font)
    draw.text((tx + hw, 62), "BHAIYA", fill=YELLOW, font=brand_font)

    tagline_font = _load_font(40, bold=False)
    draw.text((tx, 172), "Your daily dose of jobs & internships.", fill="#E2E8F0", font=tagline_font)

    pill_y = 250
    pill_h = 62
    pill_text = "FRESHERS  |  INTERNSHIPS  |  OFF-CAMPUS  |  ENTRY-LEVEL"
    pill_font = _load_font(28, bold=True)
    pw, ph = _text_size(draw, pill_text, pill_font)
    draw.rounded_rectangle(
        [(tx, pill_y), (tx + pw + 56, pill_y + pill_h)],
        radius=31,
        fill=YELLOW,
    )
    draw.text((tx + 28, pill_y + (pill_h - ph) / 2 - 3), pill_text, fill=NAVY, font=pill_font)

    img.save(output_path, "PNG")
    return output_path


def generate_personal_banner(output_path: Path, width: int = 1584, height: int = 396) -> Path:
    """Generate LinkedIn Personal Profile cover banner (1584x396, 4:1 ratio).

    Keeps all primary typography clear of the bottom-left circular avatar overlap zone
    (x < 460) so the banner stays legible on both desktop and mobile LinkedIn views.
    """
    output_path.parent.mkdir(parents=True, exist_ok=True)
    img = Image.new("RGB", (width, height), NAVY)
    draw = ImageDraw.Draw(img)

    # Top and left thin brand accent bars
    draw.rectangle([(0, 0), (18, height)], fill=YELLOW)
    draw.rectangle([(0, 0), (width, 10)], fill=YELLOW)

    # Subtle geometric decoration on far right (clear of text & avatar zone)
    draw.polygon(
        [(width - 340, 0), (width, 0), (width, height), (width - 480, height)],
        fill=NAVY_LIGHT,
    )
    draw.polygon(
        [(width - 190, 0), (width - 90, 0), (width - 230, height), (width - 330, height)],
        fill="#243B6B",
    )
    draw.rounded_rectangle([(width - 170, 96), (width - 64, 112)], radius=8, fill=YELLOW)
    draw.rounded_rectangle([(width - 130, 134), (width - 64, 148)], radius=7, fill=WHITE)
    draw.rounded_rectangle([(width - 190, 170), (width - 64, 184)], radius=7, fill=YELLOW_DARK)

    # Subtle decorative HB monogram mark in top-left safe area (above avatar circle)
    draw.rounded_rectangle([(68, 42), (132, 106)], radius=14, fill=YELLOW)
    hb_font = _load_font(28, bold=True)
    mw, mh = _text_size(draw, "HB", hb_font)
    draw.text((100 - mw / 2, 74 - mh / 2 - 2), "HB", fill=NAVY, font=hb_font)

    # Keep all primary text at x >= 460 so LinkedIn's bottom-left profile avatar never overlaps
    tx = 460

    brand_font = _load_font(66, bold=True)
    draw.text((tx, 58), "HIRING ", fill=WHITE, font=brand_font)
    hw, _ = _text_size(draw, "HIRING ", brand_font)
    draw.text((tx + hw, 58), "BHAIYA", fill=YELLOW, font=brand_font)

    tagline_font = _load_font(32, bold=False)
    draw.text(
        (tx, 150),
        "Verified Indian Fresher Jobs, Internships & Off-Campus Drives",
        fill="#E2E8F0",
        font=tagline_font,
    )

    pill_y = 222
    pill_h = 54
    pill_text = "DIRECT EMPLOYER LINKS  |  0–2 YEARS  |  ZERO SPAM"
    pill_font = _load_font(22, bold=True)
    pw, ph = _text_size(draw, pill_text, pill_font)
    draw.rounded_rectangle(
        [(tx, pill_y), (tx + pw + 48, pill_y + pill_h)],
        radius=27,
        fill=YELLOW,
    )
    draw.text((tx + 24, pill_y + (pill_h - ph) / 2 - 2), pill_text, fill=NAVY, font=pill_font)

    sub_font = _load_font(21, bold=False)
    draw.text(
        (tx, 306),
        "Daily curated openings from official company career boards.",
        fill="#CBD5E1",
        font=sub_font,
    )

    img.save(output_path, "PNG")
    return output_path


def generate_job_post_card(
    output_path: Path,
    role_title: str,
    employer: str,
    location: str,
    experience: str = "0–2 Years",
    employment_type: str = "Full-time",
    work_mode: str = "Onsite / Hybrid",
    verification_label: str = "Verified Source",
    size: int = 1080,
) -> Path:
    """Generate a reusable 1080x1080 LinkedIn job card in Hiring Bhaiya brand style."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    img = Image.new("RGB", (size, size), LIGHT_GREY)
    draw = ImageDraw.Draw(img)

    # Header navy block
    draw.rectangle([(0, 0), (size, 176)], fill=NAVY)
    draw.rectangle([(0, 170), (size, 184)], fill=YELLOW)

    # Header wordmark
    brand_font = _load_font(40, bold=True)
    draw.rounded_rectangle([(64, 54), (128, 118)], radius=14, fill=YELLOW)
    hb_font = _load_font(28, bold=True)
    mw, mh = _text_size(draw, "HB", hb_font)
    draw.text((96 - mw / 2, 86 - mh / 2 - 3), "HB", fill=NAVY, font=hb_font)

    draw.text((150, 62), "HIRING BHAIYA", fill=WHITE, font=brand_font)

    # Badge on top right
    badge_font = _load_font(24, bold=True)
    btext = "WE'RE SHARING A ROLE"
    bw, bh = _text_size(draw, btext, badge_font)
    draw.rounded_rectangle(
        [(size - bw - 104, 58), (size - 64, 114)],
        radius=28,
        fill=NAVY_LIGHT,
        outline=YELLOW,
        width=3,
    )
    draw.text((size - bw - 84, 86 - bh / 2 - 2), btext, fill=YELLOW, font=badge_font)

    # Main white card
    card_x1, card_y1, card_x2, card_y2 = 64, 240, size - 64, 900
    draw.rounded_rectangle(
        [(card_x1, card_y1), (card_x2, card_y2)],
        radius=28,
        fill=WHITE,
        outline="#E2E8F0",
        width=3,
    )

    # Yellow accent pill: Employer
    emp_font = _load_font(28, bold=True)
    emp_text = employer.upper()[:34]
    ew, eh = _text_size(draw, emp_text, emp_font)
    draw.rounded_rectangle(
        [(card_x1 + 52, card_y1 + 52), (card_x1 + 52 + ew + 44, card_y1 + 106)],
        radius=14,
        fill=YELLOW,
    )
    draw.text((card_x1 + 74, card_y1 + 79 - eh / 2 - 2), emp_text, fill=NAVY, font=emp_font)

    # Role title (wrapped)
    role_font = _load_font(54, bold=True)
    wrapped_lines = textwrap.wrap(role_title, width=24)[:3]
    y = card_y1 + 150
    for line in wrapped_lines:
        draw.text((card_x1 + 52, y), line, fill=NAVY, font=role_font)
        y += 70

    # Metadata grid
    meta_y = max(y + 42, card_y1 + 370)
    label_font = _load_font(22, bold=True)
    val_font = _load_font(28, bold=False)

    items = [
        ("LOCATION", location[:28]),
        ("EXPERIENCE", experience[:28]),
        ("TYPE", employment_type[:28]),
        ("WORK MODE", work_mode[:28]),
    ]
    col_w = (card_x2 - card_x1 - 104) // 2
    for idx, (label, value) in enumerate(items):
        col = idx % 2
        row = idx // 2
        ix = card_x1 + 52 + col * col_w
        iy = meta_y + row * 108
        draw.line([(ix, iy - 12), (ix + col_w - 36, iy - 12)], fill="#E2E8F0", width=2)
        draw.text((ix, iy), label, fill=MUTED, font=label_font)
        draw.text((ix, iy + 32), value, fill=NAVY, font=val_font)

    # Footer verification bar
    vfont = _load_font(24, bold=True)
    vtext = f"Status: {verification_label}"
    vw, vh = _text_size(draw, vtext, vfont)
    draw.rounded_rectangle(
        [(card_x1 + 52, card_y2 - 84), (card_x1 + 52 + vw + 44, card_y2 - 34)],
        radius=25,
        fill=SUCCESS_BG,
    )
    draw.text((card_x1 + 74, card_y2 - 59 - vh / 2 - 2), vtext, fill=SUCCESS, font=vfont)

    # Bottom footer strip
    footer_font = _load_font(26, bold=True)
    sub_footer = _load_font(22, bold=False)
    draw.text((64, 946), "Apply via the original employer link in the post caption.", fill=NAVY, font=footer_font)
    draw.text(
        (64, 990),
        "Follow Hiring Bhaiya for daily fresher roles, internships & career tips.",
        fill=SLATE,
        font=sub_footer,
    )

    img.save(output_path, "PNG")
    return output_path


def generate_roundup_card(
    output_path: Path,
    headline: str = "Daily Fresher & Internship Roundup",
    bullets: Optional[list[str]] = None,
    date_label: str = "TODAY'S PICKS",
    size: int = 1080,
) -> Path:
    """Generate a reusable 1080x1080 roundup graphic template."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    items = bullets or [
        "Software & IT roles (0–2 yrs)",
        "Data Analytics & AI/ML internships",
        "Marketing & Digital roles",
        "Operations & Graduate programmes",
    ]

    img = Image.new("RGB", (size, size), NAVY)
    draw = ImageDraw.Draw(img)

    # Decorative yellow corners
    draw.rectangle([(0, 0), (size, 18)], fill=YELLOW)
    draw.rectangle([(0, size - 18), (size, size)], fill=YELLOW)

    # Date pill
    pill_font = _load_font(26, bold=True)
    pw, ph = _text_size(draw, date_label, pill_font)
    draw.rounded_rectangle([(72, 76), (72 + pw + 52, 134)], radius=29, fill=YELLOW)
    draw.text((98, 105 - ph / 2 - 2), date_label, fill=NAVY, font=pill_font)

    # Brand tag top right
    brand_font = _load_font(28, bold=True)
    draw.text((size - 320, 88), "HIRING BHAIYA", fill=WHITE, font=brand_font)

    # Headline
    hfont = _load_font(62, bold=True)
    y = 185
    for line in textwrap.wrap(headline, width=20)[:3]:
        draw.text((72, y), line, fill=WHITE, font=hfont)
        y += 78

    # Bullet cards
    by = max(y + 40, 410)
    bfont = _load_font(32, bold=True)
    nfont = _load_font(28, bold=True)
    for i, item in enumerate(items[:4], start=1):
        draw.rounded_rectangle(
            [(72, by), (size - 72, by + 104)],
            radius=20,
            fill=NAVY_LIGHT,
            outline="#2F4A85",
            width=2,
        )
        draw.ellipse([(104, by + 26), (156, by + 78)], fill=YELLOW)
        nw, nh = _text_size(draw, str(i), nfont)
        draw.text((130 - nw / 2, by + 52 - nh / 2 - 2), str(i), fill=NAVY, font=nfont)
        draw.text((186, by + 32), item[:36], fill=WHITE, font=bfont)
        by += 126

    # Footer
    ffont = _load_font(26, bold=False)
    draw.text((72, 968), "Save this post  •  Original apply links in caption", fill=YELLOW, font=ffont)

    img.save(output_path, "PNG")
    return output_path
