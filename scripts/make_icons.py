"""Generate PWA icons into app/static/icons. Run: python scripts/make_icons.py"""
from pathlib import Path

from PIL import Image, ImageDraw

OUT = Path(__file__).resolve().parent.parent / "app" / "static" / "icons"
BG = (31, 58, 52)        # brand green
FG = (246, 244, 239)     # cream
ACCENT = (201, 105, 58)  # terracotta


def bag(size: int, safe: float = 1.0, bg=BG, transparent=False) -> Image.Image:
    s = size * 4  # supersample
    img = Image.new("RGBA", (s, s), (0, 0, 0, 0) if transparent else bg + (255,))
    d = ImageDraw.Draw(img)
    pad = s * (1 - 0.56 * safe) / 2
    w = s - 2 * pad
    top = pad + w * 0.28
    # bag body
    d.rounded_rectangle([pad, top, s - pad, s - pad], radius=w * 0.12, fill=FG if not transparent else (255, 255, 255, 255))
    # handle
    hw = w * 0.42
    cx = s / 2
    d.arc([cx - hw / 2, pad, cx + hw / 2, top + w * 0.2], 180, 360,
          fill=FG if not transparent else (255, 255, 255, 255), width=int(w * 0.07))
    if not transparent:
        # check mark (verified)
        p = [(cx - w * 0.17, top + w * 0.38), (cx - w * 0.04, top + w * 0.5), (cx + w * 0.2, top + w * 0.24)]
        d.line(p, fill=ACCENT, width=int(w * 0.08), joint="curve")
    return img.resize((size, size), Image.LANCZOS)


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    bag(192).save(OUT / "icon-192.png")
    bag(512).save(OUT / "icon-512.png")
    bag(512, safe=0.75).save(OUT / "maskable-512.png")       # content inside the 80% safe zone
    bag(180).convert("RGB").save(OUT / "apple-touch-icon.png")
    bag(32, safe=1.4).save(OUT / "favicon-32.png")
    bag(96, transparent=True).save(OUT / "badge-96.png")       # monochrome Android badge
    print("Icons written to", OUT)


if __name__ == "__main__":
    main()
