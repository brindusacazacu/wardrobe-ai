"""Build the outfit prompt and validate what the model returns. Pure functions (no I/O)."""

from __future__ import annotations

import json

from .prompts import OUTFIT_FORMAT, OUTFIT_RULES


def build_refs(items: list[dict]) -> tuple[list[dict], dict[str, dict]]:
    """Give every item a short ref ('i1', 'i2'...) – shorter than UUIDs and harder to hallucinate."""
    compact, by_ref = [], {}
    for n, it in enumerate(items, start=1):
        ref = f"i{n}"
        by_ref[ref] = it
        row = {
            "ref": ref,
            "cat": it.get("category"),
            "type": it.get("subcategory") or "",
            "color": it.get("color") or "",
            "pattern": it.get("pattern") or "",
            "warmth": it.get("warmth_level"),
            "styles": it.get("styles") or [],
        }
        if it.get("waterproof"):
            row["waterproof"] = True
        if it.get("_recent"):
            row["recent"] = True
        compact.append(row)
    return compact, by_ref


def build_outfit_prompt(
    compact_items: list[dict],
    weather: dict,
    slots: list[dict],
    note: str = "",
    n_outfits: int = 3,
) -> str:
    day = {
        "location": weather.get("label"),
        "date": weather.get("date"),
        "summary": weather.get("summary"),
        "hourly": [
            {"h": r["hour"], "t": r["temp"], "feels": r["feels"], "rain%": r["precip_prob"], "sky": r["desc"]}
            for r in weather.get("hours", [])
        ][::2],  # every 2nd hour is enough and saves tokens
    }
    plan = slots or [{"time": "all day", "activity": "casual day out"}]
    parts = [
        f"Create {n_outfits} different outfits for today.",
        "WEATHER: " + json.dumps(day, ensure_ascii=False),
        "ITINERARY: " + json.dumps(plan, ensure_ascii=False),
    ]
    if note.strip():
        parts.append("USER WISH: " + note.strip())
    parts.append("WARDROBE (clean items only): " + json.dumps(compact_items, ensure_ascii=False))
    parts.append(OUTFIT_RULES)
    parts.append(OUTFIT_FORMAT)
    return "\n\n".join(parts)


def validate_outfit(refs: list[str], by_ref: dict[str, dict]) -> list[str]:
    """Return a list of problems (empty = valid)."""
    problems = []
    unknown = [r for r in refs if r not in by_ref]
    if unknown:
        problems.append(f"unknown refs {unknown}")
    if len(set(refs)) != len(refs):
        problems.append("same item used twice")
    cats = [by_ref[r]["category"] for r in refs if r in by_ref]
    count = {c: cats.count(c) for c in set(cats)}
    has_dress = count.get("dress", 0) >= 1
    has_top_bottom = count.get("top", 0) >= 1 and count.get("bottom", 0) >= 1
    if not (has_dress or has_top_bottom):
        problems.append("needs a top + bottom or a dress")
    if count.get("dress", 0) > 1:
        problems.append("more than one dress")
    if count.get("bottom", 0) > 1:
        problems.append("more than one bottom")
    if count.get("top", 0) > 2:
        problems.append("more than two tops")
    if count.get("shoes", 0) != 1:
        problems.append("needs exactly one pair of shoes")
    if count.get("outerwear", 0) > 1:
        problems.append("more than one outerwear")
    if count.get("legwear", 0) > 1:
        problems.append("more than one legwear")
    return problems


def check_outfits(raw: dict, by_ref: dict[str, dict]) -> tuple[list[dict], list[str]]:
    """Split the model answer into valid outfits (with real items) and error messages."""
    valid, errors = [], []
    outfits = raw.get("outfits") if isinstance(raw, dict) else None
    if not isinstance(outfits, list):
        return [], ['answer must be {"outfits": [...]}']
    seen = set()
    for i, o in enumerate(outfits, start=1):
        if not isinstance(o, dict):
            errors.append(f"outfit {i}: not an object")
            continue
        refs = [str(r).strip() for r in (o.get("items") or [])]
        problems = validate_outfit(refs, by_ref)
        key = frozenset(refs)
        if not problems and key in seen:
            problems.append("duplicate of another outfit")
        if problems:
            errors.append(f"outfit {i} ({o.get('name', '')}): " + "; ".join(problems))
            continue
        seen.add(key)
        valid.append({
            "name": str(o.get("name") or f"Outfit {len(valid) + 1}")[:60],
            "explanation": str(o.get("explanation") or "")[:600],
            "items": [by_ref[r] for r in refs],
        })
    return valid, errors


ORDER = {"outerwear": 0, "top": 1, "dress": 2, "bottom": 3, "legwear": 4, "shoes": 5, "accessory": 6}


def sort_items(items: list[dict]) -> list[dict]:
    return sorted(items, key=lambda it: ORDER.get(it.get("category"), 9))
