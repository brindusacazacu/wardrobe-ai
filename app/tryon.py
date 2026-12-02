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


def _call_space(mannequin_path: str, garment_path: str, garment_type: str) -> str:
    from gradio_client import Client, handle_file

    s = get_settings()
    client = Client(s.tryon_space, hf_token=s.hf_token or None, verbose=False)
    result = client.predict(
        src_image_path=handle_file(mannequin_path),
        ref_image_path=handle_file(garment_path),
        ref_acceleration="False",  # the Space expects the strings "True"/"False"
        step=30,
        scale=2.5,
        seed=42,
        vt_model_type="viton_hd",
        vt_garment_type=garment_type,
        vt_repaint="False",
        api_name=s.tryon_api_name,
    )
    path = result[0] if isinstance(result, (list, tuple)) else result
    if isinstance(path, dict):
        path = path.get("path") or path.get("url")
    return path


def render(garment: Image.Image, garment_type: str) -> bytes:
    """garment_type: 'upper_body' | 'lower_body' | 'dresses' (full outfit composite)."""
    s = get_settings()
    if not os.path.exists(s.mannequin_path):
        raise TryOnUnavailable("No mannequin image configured (static/img/mannequin.png)")
    with tempfile.TemporaryDirectory() as tmp:
        gpath = os.path.join(tmp, "garment.png")
        garment.save(gpath)
        fut = _pool.submit(_call_space, s.mannequin_path, gpath, garment_type)
        try:
            out_path = fut.result(timeout=s.tryon_timeout_seconds)
        except concurrent.futures.TimeoutError as e:
            raise TryOnUnavailable("The try-on service is busy (timeout). Showing the collage instead.") from e
        except Exception as e:
            log.exception("Try-on failed")
            msg = str(e)
            if "quota" in msg.lower() or "gpu" in msg.lower():
                msg = "Daily free GPU quota used up. Try again tomorrow."
            raise TryOnUnavailable(msg) from e
        with Image.open(out_path) as im:
            im = im.convert("RGB")
            from .images import to_jpeg

            return to_jpeg(im, max_side=1024, quality=88)
