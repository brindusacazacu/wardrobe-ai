"""Virtual try-on via a public Hugging Face Space (free ZeroGPU quota, ~3-5 renders/day)."""

from __future__ import annotations

import concurrent.futures
import logging
import os
import tempfile

from PIL import Image

from .config import get_settings

log = logging.getLogger(__name__)
_pool = concurrent.futures.ThreadPoolExecutor(max_workers=1)


class TryOnUnavailable(RuntimeError):
    pass


def model_for(garment_type: str) -> str:
    """Leffa's "viton_hd" model was trained on tops only: given a skirt it paints trousers.
    "dress_code" was trained on tops, bottoms (incl. skirts) and dresses."""
    return "viton_hd" if garment_type == "upper_body" else "dress_code"


def _call_space(mannequin_path: str, garment_path: str, garment_type: str) -> str:
    from gradio_client import Client, handle_file

    s = get_settings()
    client = Client(s.tryon_space, token=s.hf_token or None, verbose=False)
    result = client.predict(
        src_image_path=handle_file(mannequin_path),
        ref_image_path=handle_file(garment_path),
        ref_acceleration=False,
        step=30,
        scale=2.5,
        seed=42,
        vt_model_type=model_for(garment_type),
        vt_garment_type=garment_type,
        vt_repaint=False,
        api_name=s.tryon_api_name,
    )
    path = result[0] if isinstance(result, (list, tuple)) else result
    if isinstance(path, dict):
        path = path.get("path") or path.get("url")
    return path


def _on_white(img: Image.Image) -> Image.Image:
    """Transparent cut-outs -> garment on a white background (what try-on models expect)."""
    rgba = img.convert("RGBA")
    bg = Image.new("RGB", rgba.size, "white")
    bg.paste(rgba, mask=rgba.getchannel("A"))
    return bg


def render(steps: list[tuple[Image.Image, str]]) -> tuple[bytes, str | None]:
    """Dress the mannequin step by step: e.g. [(top, 'upper_body'), (skirt, 'lower_body')] or
    [(dress, 'dresses')]. Each step starts from the previous result.
    Returns (jpeg, note). If a later step fails, returns the partial result with a note."""
    from .images import to_jpeg

    s = get_settings()
    if not os.path.exists(s.mannequin_path):
        raise TryOnUnavailable("No mannequin image configured (static/img/mannequin.png)")
    if not steps:
        raise TryOnUnavailable("Nothing to put on the mannequin")
    with tempfile.TemporaryDirectory() as tmp:
        person = s.mannequin_path
        for n, (garment, garment_type) in enumerate(steps):
            gpath = os.path.join(tmp, f"garment{n}.png")
            _on_white(garment).save(gpath)
            fut = _pool.submit(_call_space, person, gpath, garment_type)
            try:
                out_path = fut.result(timeout=s.tryon_timeout_seconds)
            except Exception as e:
                if isinstance(e, concurrent.futures.TimeoutError):
                    msg = "The try-on service is busy (timeout)."
                else:
                    log.exception("Try-on failed")
                    msg = str(e)
                    if "quota" in msg.lower() or "gpu" in msg.lower():
                        msg = "Daily free GPU quota used up. Try again tomorrow."
                if n == 0:
                    raise TryOnUnavailable(msg + " Showing the collage instead.") from e
                with Image.open(person) as im:  # keep what we already have
                    return to_jpeg(im.convert("RGB"), max_side=1024, quality=88), f"Only partly dressed: {msg}"
            person = os.path.join(tmp, f"step{n}.png")
            with Image.open(out_path) as im:
                im.convert("RGB").save(person)
        with Image.open(person) as im:
            return to_jpeg(im.convert("RGB"), max_side=1024, quality=88), None
