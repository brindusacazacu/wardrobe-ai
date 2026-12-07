"""LLM calls through any OpenAI-compatible endpoint (Groq by default)."""

from __future__ import annotations

import base64
import json
import logging
import re
import time

from openai import OpenAI, RateLimitError

from .config import get_settings
from .models import GarmentTags
from .prompts import OUTFIT_SYSTEM, TAG_SYSTEM, TAG_USER

log = logging.getLogger(__name__)
_client: OpenAI | None = None


class AIError(RuntimeError):
    pass


def client() -> OpenAI:
    global _client
    if _client is None:
        s = get_settings()
        if not s.llm_api_key:
            raise AIError("LLM_API_KEY is not set")
        _client = OpenAI(api_key=s.llm_api_key, base_url=s.llm_base_url, timeout=s.llm_timeout_seconds)
    return _client


def parse_json(text: str) -> dict:
    """Parse a JSON object, tolerating code fences or text around it."""
    text = (text or "").strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass
    m = re.search(r"\{.*\}", text, re.S)
    if m:
        try:
            return json.loads(m.group(0))
        except json.JSONDecodeError:
            pass
    raise AIError("Model did not return valid JSON")


_WAIT_RE = re.compile(r"try again in (?:(\d+)m)?([\d.]+)(ms|s)", re.I)
MAX_RATE_LIMIT_WAIT = 30.0  # seconds we are willing to wait in total for a free-tier rate limit


def rate_limit_wait(message: str) -> float | None:
    """'... Please try again in 1m2.5s' -> 62.5 ; '420ms' -> 0.42 ; no hint -> None."""
    m = _WAIT_RE.search(message or "")
    if not m:
        return None
    minutes = int(m.group(1) or 0)
    value = float(m.group(2))
    return minutes * 60 + (value / 1000 if m.group(3).lower() == "ms" else value)


def _chat_json(model: str, messages: list[dict], temperature: float, max_tokens: int = 1200) -> dict:
    waited = 0.0
    while True:
        try:
            resp = client().chat.completions.create(
                model=model,
                messages=messages,
                temperature=temperature,
                response_format={"type": "json_object"},
                max_tokens=max_tokens,
            )
            return parse_json(resp.choices[0].message.content)
        except AIError:
            raise
        except RateLimitError as e:  # free tier: tokens per minute – wait and try again
            wait = rate_limit_wait(str(e))
            wait = 5.0 if wait is None else wait + 0.5
            if waited + wait > MAX_RATE_LIMIT_WAIT:
                raise AIError("The AI is busy (free plan limit). Please try again in a minute.") from e
            log.info("Rate limited, waiting %.1fs", wait)
            time.sleep(wait)
            waited += wait
        except Exception as e:  # network, bad model name...
            log.exception("LLM call failed")
            raise AIError(f"AI request failed: {e}") from e


def tag_garment(jpeg_bytes: bytes) -> GarmentTags:
    s = get_settings()
    data_url = "data:image/jpeg;base64," + base64.b64encode(jpeg_bytes).decode()
    raw = _chat_json(
        s.llm_vision_model,
        [
            {"role": "system", "content": TAG_SYSTEM},
            {"role": "user", "content": [
                {"type": "text", "text": TAG_USER},
                {"type": "image_url", "image_url": {"url": data_url}},
            ]},
        ],
        temperature=0.1,
    )
    return GarmentTags.model_validate(raw)


def outfit_chat(prompt: str, history: list[dict] | None = None, max_tokens: int = 1200) -> tuple[dict, list[dict]]:
    """One outfit-generation turn. Returns (parsed answer, messages incl. answer) so we can retry."""
    s = get_settings()
    messages = history or [{"role": "system", "content": OUTFIT_SYSTEM}, {"role": "user", "content": prompt}]
    raw = _chat_json(s.llm_text_model, messages, temperature=0.8, max_tokens=max_tokens)
    return raw, messages + [{"role": "assistant", "content": json.dumps(raw)}]
