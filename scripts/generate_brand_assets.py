"""Generate Hiring Bhaiya brand identity graphics locally."""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.services.graphics import (  # noqa: E402
    generate_cover_banner,
    generate_job_post_card,
    generate_logo,
    generate_personal_banner,
    generate_roundup_card,
)


def main() -> None:
    assets_dir = ROOT / "app" / "static" / "assets"
    assets_dir.mkdir(parents=True, exist_ok=True)

    logo = generate_logo(assets_dir / "hiring-bhaiya-logo.png", size=800)
    banner_2x = generate_cover_banner(assets_dir / "hiring-bhaiya-banner-2x.png", width=2256, height=382)
    banner_1x = generate_cover_banner(assets_dir / "hiring-bhaiya-banner.png", width=2256, height=382)
    # Also save an exact 1128x191 LinkedIn size version
    from PIL import Image

    Image.open(banner_2x).resize((1128, 191), Image.Resampling.LANCZOS).save(banner_1x, "PNG")

    personal_banner = generate_personal_banner(
        assets_dir / "hiring-bhaiya-personal-banner.png",
        width=1584,
        height=396,
    )

    job_card = generate_job_post_card(
        assets_dir / "template-job-post.png",
        role_title="Software Engineer Intern (Backend)",
        employer="Example Tech India",
        location="Bengaluru / Remote",
        experience="Fresher (2026–2027 Batch)",
        employment_type="Internship",
        work_mode="Hybrid",
        verification_label="Verified Source",
    )
    roundup_card = generate_roundup_card(
        assets_dir / "template-roundup-post.png",
        headline="Daily Fresher & Internship Roundup",
        date_label="SAMPLE TEMPLATE",
    )

    print("Generated brand assets:")
    for p in (logo, banner_1x, banner_2x, personal_banner, job_card, roundup_card):
        print(f" - {p}")


if __name__ == "__main__":
    main()
