"""LLM calls through any OpenAI-compatible endpoint (Groq by default)."""

from __future__ import annotations

import base64
import json
import logging
import re

from openai import OpenAI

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


def _chat_json(model: str, messages: list[dict], temperature: float) -> dict:
    try:
        resp = client().chat.completions.create(
            model=model,
            messages=messages,
            temperature=temperature,
            response_format={"type": "json_object"},
            max_tokens=1500,
        )
    except AIError:
        raise
    except Exception as e:  # network, quota, bad model name...
        log.exception("LLM call failed")
        raise AIError(f"AI request failed: {e}") from e
    return parse_json(resp.choices[0].message.content)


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


def outfit_chat(prompt: str, history: list[dict] | None = None) -> tuple[dict, list[dict]]:
    """One outfit-generation turn. Returns (parsed answer, messages incl. answer) so we can retry."""
    s = get_settings()
    messages = history or [{"role": "system", "content": OUTFIT_SYSTEM}, {"role": "user", "content": prompt}]
    raw = _chat_json(s.llm_text_model, messages, temperature=0.8)
    return raw, messages + [{"role": "assistant", "content": json.dumps(raw)}]
