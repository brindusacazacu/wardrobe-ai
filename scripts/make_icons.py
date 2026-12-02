"""Generate the PWA icons (a simple hanger on the brand colour). Run: python scripts/make_icons.py"""

from pathlib import Path

from PIL import Image, ImageDraw

OUT = Path(__file__).resolve().parent.parent / "static" / "icons"
BG = (138, 90, 68)
FG = (246, 243, 239)


def hanger(size: int, padding: float) -> Image.Image:
    s = 4 * size  # draw big, downsample for smooth edges
    img = Image.new("RGB", (s, s), BG)
    d = ImageDraw.Draw(img)
    p = s * padding
    w = s - 2 * p
    lw = max(4, int(s * 0.045))
    cx = s / 2
    top = p + w * 0.18
    # hook
    r = w * 0.09
    d.arc([cx - r, top - r, cx + r, top + r], start=180, end=90, fill=FG, width=lw)
    neck_y = top + r * 1.6
    d.line([(cx, top + r), (cx, neck_y)], fill=FG, width=lw)
    # triangle body
    left, right, base = p + w * 0.05, s - p - w * 0.05, p + w * 0.78
    d.line([(cx, neck_y), (left, base)], fill=FG, width=lw, joint="curve")
    d.line([(cx, neck_y), (right, base)], fill=FG, width=lw, joint="curve")
    d.line([(left, base), (right, base)], fill=FG, width=lw)
    for x, y in [(left, base), (right, base), (cx, neck_y)]:
        d.ellipse([x - lw / 2, y - lw / 2, x + lw / 2, y + lw / 2], fill=FG)
    return img.resize((size, size), Image.LANCZOS)


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    hanger(192, 0.16).save(OUT / "icon-192.png")
    hanger(512, 0.16).save(OUT / "icon-512.png")
    hanger(512, 0.26).save(OUT / "icon-maskable-512.png")  # extra safe zone for Android masks
    print("Icons written to", OUT)
