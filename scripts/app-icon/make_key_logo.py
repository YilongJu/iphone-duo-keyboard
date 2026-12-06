"""Draws the app logo that the keyboard shows in place of a return key that only breaks the line.

The logo is the app icon (App/Assets.xcassets/AppIcon.appiconset/icon-1024.png) with the round
corners of an iOS app icon, 40 points on a side, at 2x and 3x. The keyboard extension cannot read
the app's asset catalog, so the two files live in Shared, beside the other images of the keys.

Usage, from the repository root:
    uv run --with pillow python scripts/app-icon/make_key_logo.py
"""
from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[2]
ICON = ROOT / "App" / "Assets.xcassets" / "AppIcon.appiconset" / "icon-1024.png"
POINTS = 40
# iOS rounds an app icon with a corner radius of about 22.37 percent of its side.
CORNER_SHARE = 0.2237
# The mask is drawn this many times larger, then reduced, for smooth corners.
SUPERSAMPLE = 8


def logo(pixels: int) -> Image.Image:
    icon = Image.open(ICON).convert("RGB").resize((pixels, pixels), Image.LANCZOS)
    big = pixels * SUPERSAMPLE
    mask = Image.new("L", (big, big), 0)
    ImageDraw.Draw(mask).rounded_rectangle([0, 0, big - 1, big - 1], radius=big * CORNER_SHARE, fill=255)
    mask = mask.resize((pixels, pixels), Image.LANCZOS)
    result = icon.convert("RGBA")
    result.putalpha(mask)
    return result


def main() -> None:
    for scale in (2, 3):
        path = ROOT / "Shared" / f"duo-logo@{scale}x.png"
        logo(POINTS * scale).save(path, "PNG")
        print("wrote", path)


if __name__ == "__main__":
    main()
