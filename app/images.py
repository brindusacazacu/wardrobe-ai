"""Image helpers: decode/resize and background removal.

Background removal runs the U2-Net family of models (from the rembg project) directly with
onnxruntime. That needs ~180 MB RAM instead of ~750 MB with the rembg package, so it fits
on a free 512 MB server."""

from __future__ import annotations

import io
import logging
import os
import threading
from pathlib import Path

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
# One background removal at a time: each run briefly needs ~250 MB on top of the app, so two
# at once (several uploads, or a retry while the first is still running) would exceed 512 MB
# and the server would be killed (502 Bad Gateway).
_run_lock = threading.Lock()


def load_image(data: bytes, max_side: int = 2048) -> Image.Image:
    """Decode and shrink right away: a full-size phone photo (12+ MP) would otherwise use
    ~50 MB per copy, a lot on a 512 MB server."""
    img = Image.open(io.BytesIO(data))
    if img.format == "JPEG":
        img.draft("RGB", (max_side, max_side))  # decode JPEGs at reduced size (cheap)
    img = ImageOps.exif_transpose(img)
    if max(img.size) > max_side:
        img.thumbnail((max_side, max_side), Image.LANCZOS)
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


MODEL_URL = "https://github.com/danielgatis/rembg/releases/download/v0.0.0/{name}.onnx"
_MEAN = (0.485, 0.456, 0.406)
_STD = (0.229, 0.224, 0.225)


def model_path(name: str) -> Path:
    return Path(os.environ.get("MODEL_DIR", Path.home() / ".dulap-models")) / f"{name}.onnx"


def ensure_model(name: str) -> Path:
    """Download the model once (the Docker build does this ahead of time)."""
    path = model_path(name)
    if not path.exists():
        import httpx

        path.parent.mkdir(parents=True, exist_ok=True)
        log.info("Downloading background-removal model %s", name)
        tmp = path.with_suffix(".part")
        with httpx.stream("GET", MODEL_URL.format(name=name), follow_redirects=True, timeout=300) as r:
            r.raise_for_status()
            with open(tmp, "wb") as f:
                for chunk in r.iter_bytes(1 << 20):
                    f.write(chunk)
        tmp.replace(path)
    return path


def _session_for_model():
    global _session
    with _session_lock:
        if _session is None:
            import onnxruntime as ort

            so = ort.SessionOptions()
            so.enable_cpu_mem_arena = False  # keep memory low
            so.enable_mem_pattern = False  # no big up-front buffer: ~100 MB lower peak
            so.intra_op_num_threads = 1
            _session = ort.InferenceSession(
                str(ensure_model(get_settings().rembg_model)), so, providers=["CPUExecutionProvider"]
            )
    return _session


def _predict_mask(img: Image.Image) -> Image.Image:
    import numpy as np

    sess = _session_for_model()
    x = np.asarray(img.resize((320, 320), Image.LANCZOS), dtype=np.float32)
    x = x / max(float(x.max()), 1e-6)
    x = (x - np.array(_MEAN, np.float32)) / np.array(_STD, np.float32)
    x = x.transpose(2, 0, 1)[None].astype(np.float32)
    with _run_lock:
        pred = sess.run(None, {sess.get_inputs()[0].name: x})[0][0, 0]
    pred = (pred - pred.min()) / max(float(pred.max() - pred.min()), 1e-6)
    return Image.fromarray((pred * 255).astype(np.uint8)).resize(img.size, Image.LANCZOS)


def cutout(img: Image.Image, max_side: int = 768) -> Image.Image | None:
    """Remove the background and crop to the garment. Returns None if disabled or it fails."""
    if not get_settings().rembg_enabled:
        return None
    try:
        out = resize_max(img.convert("RGB"), max_side)
        out.putalpha(_predict_mask(out))
        bbox = out.getchannel("A").point(lambda a: 255 if a > 20 else 0).getbbox()
        if bbox:
            out = out.crop(bbox)
        return out
    except Exception:
        log.exception("Background removal failed; keeping original")
        return None
