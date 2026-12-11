"""LLM calls through any OpenAI-compatible endpoint (Groq by default)."""

from __future__ import annotations

import base64
import json
import logging
import re
import time

from openai import APIStatusError, OpenAI, RateLimitError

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


_WAIT_RE = re.compile(r"try again in (?:(\d+)h)?(?:(\d+)m(?!s))?(?:([\d.]+)(ms|s))?", re.I)
MAX_RATE_LIMIT_WAIT = 30.0  # seconds we are willing to wait in total for a free-tier rate limit


def rate_limit_wait(message: str) -> float | None:
    """'... try again in 1m2.5s' -> 62.5 ; '1h2m' -> 3720 ; '420ms' -> 0.42 ; no hint -> None."""
    m = _WAIT_RE.search(message or "")
    if not m or not any(m.groups()):
        return None
    hours, minutes = int(m.group(1) or 0), int(m.group(2) or 0)
    value = float(m.group(3) or 0)
    secs = value / 1000 if (m.group(4) or "").lower() == "ms" else value
    return hours * 3600 + minutes * 60 + secs


def _human_wait(seconds: float | None) -> str:
    """62.5 -> '~2 min' ; 3900 -> '~1 h 5 min' ; None or under a minute -> 'a minute'."""
    if not seconds or seconds <= 60:
        return "a minute"
    minutes = int(-(-seconds // 60))  # round up
    if minutes < 60:
        return f"~{minutes} min"
    h, m = divmod(minutes, 60)
    return f"~{h} h {m} min" if m else f"~{h} h"


def rate_limit_message(message: str) -> str:
    """Tell the user which free-plan limit was hit and how long it lasts."""
    wait = _human_wait(rate_limit_wait(message))
    if re.search(r"per day|(TPD|RPD)", message or "", re.I):
        return f"Daily AI limit reached (free plan). Please try again in {wait}."
    return f"The AI is busy (free plan limit). Please try again in {wait}."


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
                log.warning("Rate limited: %s", e)
                raise AIError(rate_limit_message(str(e))) from e
            log.info("Rate limited, waiting %.1fs", wait)
            time.sleep(wait)
            waited += wait
        except APIStatusError as e:
            if e.status_code == 413:  # one request bigger than the free plan's per-minute token budget
                log.warning("Request too large: %s", e)
                raise AIError("Too much for the free AI plan in one go. Try again with fewer activities or a "
                              "shorter note, or upgrade the Groq plan.") from e
            log.exception("LLM call failed")
            raise AIError(f"AI request failed: {e}") from e
        except Exception as e:  # network, bad model name...
            log.exception("LLM call failed")
            raise AIError(f"AI request failed: {e}") from e


# The tag JSON is ~150 tokens. Groq checks the free per-minute/per-day budgets against prompt + max_tokens,
# so asking for less room than the 1200 default lets more photos through.
TAG_MAX_TOKENS = 400
TAG_IMAGE_SIDE = 768  # plenty for category/colour/pattern; image tokens grow with pixel count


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
        max_tokens=TAG_MAX_TOKENS,
    )
    return GarmentTags.model_validate(raw)


def outfit_chat(prompt: str, history: list[dict] | None = None, max_tokens: int = 1200) -> tuple[dict, list[dict]]:
    """One outfit-generation turn. Returns (parsed answer, messages incl. answer) so we can retry."""
    s = get_settings()
    messages = history or [{"role": "system", "content": OUTFIT_SYSTEM}, {"role": "user", "content": prompt}]
    raw = _chat_json(s.llm_text_model, messages, temperature=0.8, max_tokens=max_tokens)
    return raw, messages + [{"role": "assistant", "content": json.dumps(raw)}]
