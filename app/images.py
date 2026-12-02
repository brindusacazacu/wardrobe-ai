"""Image helpers: decode/resize, background removal (rembg), composites for try-on."""

from __future__ import annotations

import io
import logging
import threading

from PIL import Image, ImageOps

from .config import get_settings

log = logging.getLogger(__name__)

try:  # iPhone HEIC photos, if the browser did not already convert them
    from pillow_heif import register_heif_opener

    register_heif_opener()
except Exception:  # pragma: no cover - optional
    pass

_session = None
_session_lock = threading.Lock()


def load_image(data: bytes) -> Image.Image:
    img = Image.open(io.BytesIO(data))
    img = ImageOps.exif_transpose(img)
    return img


def resize_max(img: Image.Image, max_side: int) -> Image.Image:
    img = img.copy()
    img.thumbnail((max_side, max_side), Image.LANCZOS)
    return img


def to_jpeg(img: Image.Image, max_side: int = 1024, quality: int = 85) -> bytes:
    img = resize_max(img, max_side)
    if img.mode in ("RGBA", "LA", "P"):
        bg = Image.new("RGB", img.size, "white")
        rgba = img.convert("RGBA")
        bg.paste(rgba, mask=rgba.split()[-1])
        img = bg
    else:
        img = img.convert("RGB")
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=quality, optimize=True)
    return buf.getvalue()


def to_png(img: Image.Image) -> bytes:
    buf = io.BytesIO()
    img.save(buf, "PNG", optimize=True)
    return buf.getvalue()


def _rembg_session():
    global _session
    with _session_lock:
        if _session is None:
            from rembg import new_session

            _session = new_session(get_settings().rembg_model)
    return _session


def cutout(img: Image.Image, max_side: int = 768) -> Image.Image | None:
    """Remove the background and crop to the garment. Returns None if rembg is unavailable."""
    if not get_settings().rembg_enabled:
        return None
    try:
        from rembg import remove

        small = resize_max(img.convert("RGB"), max_side)
        out = remove(small, session=_rembg_session())
        bbox = out.getchannel("A").point(lambda a: 255 if a > 20 else 0).getbbox()
        if bbox:
            out = out.crop(bbox)
        return out
    except Exception:
        log.exception("Background removal failed; keeping original")
        return None


def compose_garments(images: list[Image.Image], size: tuple[int, int] = (768, 1024)) -> Image.Image:
    """Stack garment images vertically (top above bottom) on white, for a full-body try-on."""
    w, h = size
    canvas = Image.new("RGB", size, "white")
    if not images:
        return canvas
    slot_h = h // len(images)
    for i, g in enumerate(images):
        g = g.convert("RGBA")
        g.thumbnail((int(w * 0.9), int(slot_h * 0.95)), Image.LANCZOS)
        x = (w - g.width) // 2
        y = i * slot_h + (slot_h - g.height) // 2
        canvas.paste(g, (x, y), g)
    return canvas
