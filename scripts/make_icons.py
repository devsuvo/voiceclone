"""Draw the app icon (same design as frontend/public/favicon.svg) and save it for each OS.

    python scripts/make_icons.py

Writes assets/icon.png (1024 px), assets/icon.ico (Windows shortcut) and
Voice Clone.app/Contents/Resources/AppIcon.icns (macOS app).
"""
from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
BLUE, RED, WHITE = "#0915AA", "#ec1b23", "#ffffff"


def draw(size: int = 1024) -> Image.Image:
    s = size / 64  # the SVG is drawn on a 64 x 64 grid
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([0, 0, size - 1, size - 1], radius=14 * s, fill=BLUE)
    for x, y, h in [(13, 26, 12), (23, 18, 28), (33, 12, 40), (43, 22, 20)]:
        d.rounded_rectangle([x * s, y * s, (x + 6) * s, (y + h) * s], radius=3 * s, fill=WHITE)
    d.ellipse([47 * s, 45 * s, 57 * s, 55 * s], fill=RED)
    return img


def main() -> None:
    img = draw(1024)
    assets = ROOT / "assets"
    assets.mkdir(exist_ok=True)
    img.save(assets / "icon.png")
    img.save(assets / "icon.ico", sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
    res = ROOT / "Voice Clone.app" / "Contents" / "Resources"
    res.mkdir(parents=True, exist_ok=True)
    # macOS icons leave about 10 % empty space around the tile, so it lines up with other Dock icons
    mac = Image.new("RGBA", (1024, 1024), (0, 0, 0, 0))
    mac.paste(draw(824), (100, 100))
    mac.save(res / "AppIcon.icns")
    print("Icons written:", assets / "icon.png", assets / "icon.ico", res / "AppIcon.icns")


if __name__ == "__main__":
    main()
