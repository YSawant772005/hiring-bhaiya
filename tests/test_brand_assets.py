"""Tests for Hiring Bhaiya brand PNG assets and personal banner generator."""

from pathlib import Path

import pytest
from PIL import Image

from app.services.graphics import NAVY, YELLOW, generate_personal_banner

ASSETS_DIR = Path(__file__).resolve().parent.parent / "app" / "static" / "assets"

EXPECTED_ASSETS: dict[str, tuple[int, int]] = {
    "hiring-bhaiya-logo.png": (800, 800),
    "hiring-bhaiya-banner.png": (1128, 191),
    "hiring-bhaiya-banner-2x.png": (2256, 382),
    "hiring-bhaiya-personal-banner.png": (1584, 396),
    "template-job-post.png": (1080, 1080),
    "template-roundup-post.png": (1080, 1080),
}


def _hex_to_rgb(hex_color: str) -> tuple[int, int, int]:
    hex_color = hex_color.lstrip("#")
    return tuple(int(hex_color[i : i + 2], 16) for i in (0, 2, 4))  # type: ignore[return-value]


def _has_close_color(img: Image.Image, target_rgb: tuple[int, int, int], tolerance: int = 12) -> bool:
    # Sample image pixels via quantize/resize or direct getcolors / stride scan for speed
    colors = img.getcolors(maxcolors=256 * 256)
    if colors is not None:
        return any(
            abs(c[0] - target_rgb[0]) <= tolerance
            and abs(c[1] - target_rgb[1]) <= tolerance
            and abs(c[2] - target_rgb[2]) <= tolerance
            for _, c in colors
        )
    small = img.resize((200, 200), Image.Resampling.NEAREST)
    for rgb in small.getdata():
        if (
            abs(rgb[0] - target_rgb[0]) <= tolerance
            and abs(rgb[1] - target_rgb[1]) <= tolerance
            and abs(rgb[2] - target_rgb[2]) <= tolerance
        ):
            return True
    return False


@pytest.mark.parametrize("filename,expected_size", list(EXPECTED_ASSETS.items()))
def test_brand_asset_exists_decodes_and_matches_palette(filename: str, expected_size: tuple[int, int]):
    asset_path = ASSETS_DIR / filename
    assert asset_path.is_file(), f"Missing brand asset: {asset_path}"

    with Image.open(asset_path) as img:
        img.verify()

    with Image.open(asset_path) as img:
        img.load()
        assert img.format == "PNG"
        assert img.mode == "RGB"
        assert img.size == expected_size

        navy_rgb = _hex_to_rgb(NAVY)
        yellow_rgb = _hex_to_rgb(YELLOW)
        assert _has_close_color(img, navy_rgb), f"{filename} missing Hiring Bhaiya Navy ({NAVY})"
        assert _has_close_color(img, yellow_rgb), f"{filename} missing Hiring Bhaiya Yellow ({YELLOW})"


def test_personal_banner_avoids_bottom_left_avatar_zone(tmp_path: Path):
    out = tmp_path / "personal-banner.png"
    result = generate_personal_banner(out)
    assert result == out
    assert out.is_file()

    navy_rgb = _hex_to_rgb(NAVY)
    with Image.open(out) as img:
        assert img.size == (1584, 396)
        assert img.mode == "RGB"
        # Bottom-left avatar overlap zone (x in [24, 420), y in [160, 396)) should stay solid Navy
        crop = img.crop((24, 160, 420, 396))
        colors = crop.getcolors(maxcolors=1000)
        assert colors is not None
        assert len(colors) == 1
        assert colors[0][1] == navy_rgb
