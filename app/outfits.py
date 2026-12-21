"""Build the outfit prompt and validate what the model returns. Pure functions (no I/O)."""

from __future__ import annotations

import json

from . import occasion
from .prompts import OUTFIT_FORMAT, OUTFIT_RULES, TRIP_FORMAT, TRIP_RULES


def wears_left(item: dict) -> int | None:
    """How many more days an item can be worn before it needs a wash (None = never needs one)."""
    wash_after = item.get("wash_after")
    wash_after = 2 if wash_after is None else int(wash_after)
    if wash_after == 0:
        return None
    return max(1, wash_after - int(item.get("wears_since_wash") or 0))


def build_refs(items: list[dict], with_wears: bool = False) -> tuple[list[dict], dict[str, dict]]:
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
        if it.get("_pack_only"):
            row["pack_only"] = True
        if occasion.is_thin_blouse(it):
            row["layer"] = "blouse"
        elif occasion.goes_over_blouse(it):
            row["layer"] = "over"
        if with_wears and wears_left(it) is not None:
            row["wears_left"] = wears_left(it)
        compact.append(row)
    return compact, by_ref


def wardrobe_table(compact_items: list[dict]) -> str:
    """One line per item instead of JSON objects: repeating the keys on every item cost ~3x the tokens,
    and Groq's free tier refuses any single request over its per-minute budget (413)."""
    lines = ["ref|cat|type|color|pattern|warmth|styles|flags"]
    for c in compact_items:
        flags = []
        if c.get("waterproof"):
            flags.append("waterproof")
        if c.get("recent"):
            flags.append("recent")
        if c.get("pack_only"):
            flags.append("pack_only")
        if c.get("layer"):
            flags.append(c["layer"])
        if c.get("wears_left") is not None:
            flags.append(f"wears_left={c['wears_left']}")
        cells = [c["ref"], c.get("cat") or "", c.get("type") or "", c.get("color") or "", c.get("pattern") or "",
                 str(c.get("warmth") or ""), ",".join(c.get("styles") or []), " ".join(flags)]
        lines.append("|".join(str(x).replace("|", "/").replace("\n", " ") for x in cells))
    return "\n".join(lines)


def build_outfit_prompt(
    compact_items: list[dict],
    weather: dict,
    slots: list[dict],
    note: str = "",
    n_outfits: int = 3,
    dress_code: str | None = None,
    anchor_ref: str | None = None,
    when: str = "today",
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
        f"Create {n_outfits} different outfits for {when}.",
        "WEATHER: " + json.dumps(day, ensure_ascii=False),
        "ITINERARY: " + json.dumps(plan, ensure_ascii=False),
    ]
    if note.strip():
        parts.append("USER WISH: " + note.strip())
    if dress_code:
        parts.append("DRESS CODE: " + occasion.DRESS_CODES[dress_code])
    if anchor_ref:
        parts.append(f"MUST INCLUDE: the user wants to wear {anchor_ref}. EVERY outfit must contain {anchor_ref}: "
                     "build each outfit around it and make the other pieces match it. Rule 9 still applies to "
                     f"the other pieces; reusing {anchor_ref} in every outfit is required, not a repeat.")
    parts.append("WARDROBE (clean items only, one per line):\n" + wardrobe_table(compact_items))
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


SKIRTISH = ("skirt", "skort", "shorts", "culotte")  # "skirt" also matches pants-skirt / skirt pants


def _bare_legs(items: list[dict]) -> bool:
    return any(
        i["category"] == "dress"
        or (i["category"] == "bottom" and any(k in (i.get("subcategory") or "").lower() for k in SKIRTISH))
        for i in items
    )


def bare_legs_possible(items: list[dict]) -> bool:
    return any(_bare_legs([i]) for i in items)


def weather_problems(items: list[dict], weather: dict, wardrobe: list[dict], anchor: str | None = None) -> list[str]:
    """Hard weather rules, checked in code (the model sometimes ignores them).
    A rule only applies if the wardrobe actually has something that would satisfy it.
    anchor: id of the piece the user chose to wear; rules it alone breaks are not held against the outfit."""
    s = weather.get("summary") or {}
    if not s:
        return []
    feels_min = s.get("feels_min", s.get("temp_min"))
    temp_max = s.get("temp_max")
    has = lambda pred: any(pred(i) for i in wardrobe)  # noqa: E731
    names = lambda pred: [i.get("subcategory") or i["category"] for i in items if pred(i)]  # noqa: E731
    problems = []

    # Only a real coat counts: demanding any "outerwear" put a blazer or a gilet in every single winter outfit
    chosen = lambda i: anchor is not None and i.get("id") == anchor  # noqa: E731
    anchored_outer = any(chosen(i) and i["category"] == "outerwear" for i in items)  # no room for a coat
    if (not anchored_outer and feels_min is not None and feels_min < 12 and occasion.warm_coats(wardrobe, feels_min)
            and not occasion.warm_coats(items, feels_min)):
        problems.append(f"it feels like {feels_min}°C: add warm outerwear (a coat, not a blazer or gilet)")
    body = [i for i in items if i["category"] in ("top", "dress", "outerwear")]  # a blazer is a layer too
    if (feels_min is not None and feels_min < 8 and len(body) == 1 and body[0]["warmth_level"] < 3
            and not chosen(body[0])
            and has(lambda i: i["category"] == "top" and i["warmth_level"] >= 3)):
        problems.append(f"too thin for {feels_min}°C: use a warmer top or dress (or a 'blouse' piece under an 'over' piece)")
    legwear = [i for i in items if i["category"] == "legwear"]
    if legwear and not _bare_legs(items):
        problems.append("legwear only goes with a skirt, shorts or a dress")
    if _bare_legs(items) and feels_min is not None:
        if feels_min < 15 and not legwear and has(lambda i: i["category"] == "legwear"):
            problems.append(f"bare legs at {feels_min}°C: add legwear")
        if feels_min < 5 and any(i["warmth_level"] <= 2 for i in legwear) and has(
                lambda i: i["category"] == "legwear" and i["warmth_level"] >= 4):
            problems.append("too cold for sheer tights: use the warmest legwear")
    if legwear and feels_min is not None and feels_min >= 18 and not any(chosen(i) for i in legwear):
        problems.append(f"no legwear when it is {feels_min}°C or warmer")
    if temp_max is not None and temp_max >= 27:
        hot = names(lambda i: i["category"] != "shoes" and not chosen(i)
                    and i["warmth_level"] >= (4 if i["category"] in ("bottom", "dress") else 3))
        if hot:
            problems.append(f"too warm for {temp_max}°C: {', '.join(hot)}")
    if s.get("rain_hours") and not any(i.get("waterproof") for i in items) and has(lambda i: i.get("waterproof")):
        problems.append("rain expected: use waterproof shoes or outerwear")
    return problems


def fix_legwear(outfit: dict, weather: dict, wardrobe: list[dict], anchor: str | None = None) -> None:
    """Repair the model's most common slip here instead of rejecting the outfit: drop tights under trousers,
    add the warmest ones to bare legs in the cold."""
    feels_min = (weather.get("summary") or {}).get("feels_min")
    items = outfit["items"]
    if not _bare_legs(items):
        outfit["items"] = [i for i in items if i["category"] != "legwear" or i.get("id") == anchor]
    elif feels_min is not None and feels_min < 15 and not any(i["category"] == "legwear" for i in items):
        tights = [i for i in wardrobe if i["category"] == "legwear"]
        if tights:
            outfit["items"] = items + [max(tights, key=lambda i: i["warmth_level"])]


def _clash(a: dict, b: dict, anchor: str | None) -> bool:
    """Too alike to show both: sharing a top, bottom or dress; with a chosen piece (shared by design, and
    with a dress often the coat too) only being the very same outfit."""
    ka, kb = _key(a, anchor), _key(b, anchor)
    return ka == kb if anchor else bool(ka & kb)


def fill_up(valid: list[dict], spare: list[dict], n: int, anchor: str | None = None) -> list[dict]:
    """Still fewer than n good outfits after the retry: complete them with rule-breakers that at least
    share no top, bottom or dress with the others and have no clashing pieces."""
    out = list(valid)
    for o in spare:
        if len(out) >= n:
            break
        if not occasion.style_problems(o["items"]) and not any(_clash(o, x, anchor) for x in out):
            out.append(o)
    return out


def parse_outfit(o, by_ref: dict[str, dict], fallback_name: str) -> tuple[dict | None, list[str]]:
    """One outfit from the model answer -> ({name, explanation, items, pack, refs}, structural problems)."""
    if not isinstance(o, dict):
        return None, ["not an object"]
    refs = [str(r).strip() for r in (o.get("items") or [])]
    problems = validate_outfit(refs, by_ref)
    packed = [r for r in refs if by_ref.get(r, {}).get("_pack_only")]
    if packed:
        problems.append(f'{", ".join(packed)} can only go in "pack"')
    problems += occasion.layer_problems([by_ref[r] for r in refs if r in by_ref])
    if problems:
        return None, problems
    pack_refs = [r for r in dict.fromkeys(str(p).strip() for p in (o.get("pack") or []))
                 if r in by_ref and r not in refs]
    return {
        "name": str(o.get("name") or fallback_name)[:60],
        "explanation": str(o.get("explanation") or "")[:600],
        "items": [by_ref[r] for r in refs],
        "pack": [by_ref[r] for r in pack_refs],
        "refs": refs + pack_refs,
    }, []


MAIN_CLOTHES = ("top", "bottom", "dress")


def around(items: list[dict], anchor: dict) -> list[dict]:
    """The pieces that can be worn with `anchor` (which is always in the result, first): drops the ones that
    would take its place (another dress for a dress, other shoes for shoes...) so the AI can't leave it out."""
    cat = anchor["category"]
    blouse, over = occasion.is_thin_blouse, occasion.goes_over_blouse

    def fits(i: dict) -> bool:
        c = i["category"]
        if c == cat and c != "accessory":
            # the one layering the user wears: a thin blouse under a short-sleeved dress or hoodie
            return c == "top" and ((blouse(anchor) and over(i)) or (over(anchor) and blouse(i)))
        if cat == "dress":
            return c != "bottom" and (c != "top" or (over(anchor) and blouse(i)))
        if cat == "top":
            return c != "dress" or (blouse(anchor) and over(i))
        if cat == "bottom":
            return c != "dress"
        if cat == "legwear":
            return c != "bottom" or _bare_legs([i])
        return True

    rest = [i for i in items if i.get("id") != anchor.get("id") and (fits(i) or i.get("_pack_only"))]
    clean = {k: v for k, v in anchor.items() if k != "_pack_only"}
    return [clean] + rest


def outfit_key(items: list[dict], anchor: str | None = None) -> frozenset:
    """What makes an outfit "new": its main clothes. Swapping only shoes, coat, tights or accessories
    gives the same outfit. With an anchor (the piece every outfit must have) that piece doesn't count; when it
    is the only main piece (a dress), the other pieces are what tells the outfits apart."""
    ids = frozenset(it.get("id") for it in items if it.get("category") in MAIN_CLOTHES) - {anchor}
    if anchor is not None and not ids:
        ids = frozenset(it.get("id") for it in items) - {anchor}
    return ids


def _key(outfit: dict, anchor: str | None = None) -> frozenset:
    return outfit_key(outfit["items"], anchor)


PLENTY = 6  # with at least this many tops (or bottoms) to choose from, one day's outfits must not share any


def _repeats(items: list[dict], accepted: list[dict], wardrobe: list[dict], recent: set[frozenset],
             anchor: str | None = None) -> list[str]:
    """What makes this outfit too similar to the others of today, or to one suggested in the last days."""
    problems = []
    used = {it["id"] for o in accepted for it in o["items"]} - {anchor}
    size = lambda cat: sum(i["category"] == cat for i in wardrobe)  # noqa: E731
    again = [_label(i) for i in items if i["id"] in used and (
        (i["category"] in ("top", "bottom") and size(i["category"]) >= PLENTY)
        or i["category"] == "dress"
        or (i["category"] == "outerwear" and not occasion.is_coat(i)))]
    if again:
        problems.append("already used in another outfit, choose something else: " + ", ".join(again))
    if outfit_key(items) in recent and size("top") >= PLENTY:
        problems.append("already suggested in the last days: change the clothes")
    return problems


def check_outfits(
    raw: dict, by_ref: dict[str, dict], weather: dict | None = None,
    accepted: list[dict] | None = None, recent: set[frozenset] | None = None, anchor: str | None = None,
) -> tuple[list[dict], list[str], list[dict]]:
    """Split the model answer into:
    - valid outfits (structure + weather rules OK),
    - error messages (sent back to the model on retry),
    - outfits that are well-formed but break a weather, style or variety rule (used only as a last resort).
    accepted: good outfits from an earlier attempt; recent: keys of outfits suggested in the last days;
    anchor: id of the item every outfit must contain."""
    valid, errors, weather_bad = [], [], []
    outfits = raw.get("outfits") if isinstance(raw, dict) else None
    if not isinstance(outfits, list):
        return [], ['answer must be {"outfits": [...]}'], []
    wardrobe = [i for i in by_ref.values() if not i.get("_pack_only")]
    accepted = accepted or []
    seen = {_key(o, anchor) for o in accepted}
    anchor_ref = next((r for r, it in by_ref.items() if anchor is not None and it.get("id") == anchor), None)
    for i, o in enumerate(outfits, start=1):
        outfit, problems = parse_outfit(o, by_ref, f"Outfit {len(valid) + 1}")
        if outfit and anchor_ref and anchor_ref not in outfit["refs"][: len(outfit["items"])]:
            outfit, problems = None, [f"must include {anchor_ref} ({_label(by_ref[anchor_ref])})"]
        if outfit and _key(outfit, anchor) in seen:
            outfit, problems = None, ["same top/bottom/dress as another outfit: change the clothes, not just accessories"]
        if not outfit:
            name = o.get("name", "") if isinstance(o, dict) else ""
            errors.append(f"outfit {i} ({name}): " + "; ".join(problems))
            continue
        seen.add(_key(outfit, anchor))
        if weather:
            fix_legwear(outfit, weather, wardrobe, anchor)
        rule_problems = weather_problems(outfit["items"], weather, wardrobe, anchor) if weather else []
        rule_problems += occasion.style_problems(outfit["items"])
        rule_problems += _repeats(outfit["items"], accepted + valid, wardrobe, recent or set(), anchor)
        if rule_problems:
            errors.append(f"outfit {i} ({outfit['name']}): " + "; ".join(rule_problems))
            weather_bad.append(outfit)
            continue
        valid.append(outfit)
    return valid, errors, weather_bad


# ---------- trips ----------

def build_trip_prompt(compact_items: list[dict], label: str, days: list[dict], note: str = "",
                      per_day: int = 1) -> str:
    n = len(days)
    plan = [{"day": k, "date": d["date"], "weather": _day_weather(d)} for k, d in enumerate(days, start=1)]
    if per_day == 2:
        what = ("For EACH day create 2 outfits: first a daytime outfit, then an evening outfit "
                "(a bit smarter, for dinner or going out). They may share pieces such as the coat or shoes.")
    else:
        what = "For EACH day create 1 outfit."
    parts = [
        f"Plan outfits for a {n}-day trip to {label}. {what}",
        "DAYS: " + json.dumps(plan, ensure_ascii=False),
    ]
    if note.strip():
        parts.append("ABOUT THE TRIP: " + note.strip())
    parts.append("WARDROBE (clean items only, one per line):\n" + wardrobe_table(compact_items))
    parts.append(OUTFIT_RULES)
    parts.append(TRIP_RULES)
    parts.append(TRIP_FORMAT.replace("{N}", str(per_day)))
    return "\n\n".join(parts)


def _day_weather(day: dict) -> dict:
    s = day.get("summary") or {}
    if not s:
        return {"unknown": True}
    w = {"min": s.get("temp_min"), "max": s.get("temp_max"), "feels_min": s.get("feels_min"),
         "sky": s.get("conditions")}
    if s.get("rain_hours"):
        w["rain"] = True
    if day.get("estimate"):
        w["estimate"] = True
    return w


def _label(item: dict) -> str:
    return " ".join(x for x in (item.get("color"), item.get("subcategory") or item.get("category")) if x)


def check_trip(raw: dict, by_ref: dict[str, dict], days: list[dict], per_day: int = 1) -> dict:
    """Check a whole trip plan. Returns
    {"days": [[outfit, ...] per day], "errors": [...for the model...], "warnings": [...for the user...],
     "missing": number of outfits that could not be used}.
    Outfits that break a weather or laundry rule are kept (with an error for the retry): a complete plan
    is more useful than a perfect one with holes."""
    plan: list[list[dict]] = [[] for _ in days]
    errors, warnings = [], []
    raw_days = raw.get("days") if isinstance(raw, dict) else None
    if not isinstance(raw_days, list):
        return {"days": plan, "errors": ['answer must be {"days": [...]}'], "warnings": [],
                "missing": len(days) * per_day}
    by_day: dict[int, dict] = {}
    for idx, d in enumerate(raw_days, start=1):
        if isinstance(d, dict):
            k = d.get("day")
            by_day.setdefault(k if isinstance(k, int) and 1 <= k <= len(days) else idx, d)

    wardrobe = list(by_ref.values())
    seen: dict[frozenset, int] = {}
    used_on: dict[str, set[int]] = {}
    missing = 0
    for k, day in enumerate(days, start=1):
        outs = (by_day.get(k) or {}).get("outfits") or []
        outs = outs if isinstance(outs, list) else []
        for j in range(per_day):
            what = f"day {k}" + (f" outfit {j + 1}" if per_day > 1 else "")
            if j >= len(outs):
                errors.append(f"{what}: missing")
                missing += 1
                continue
            outfit, problems = parse_outfit(outs[j], by_ref, f"Day {k}")
            if not outfit:
                errors.append(f"{what}: " + "; ".join(problems))
                missing += 1
                continue
            if _key(outfit) in seen:
                errors.append(f"{what}: same top/bottom/dress as day {seen[_key(outfit)]}")
            seen.setdefault(_key(outfit), k)
            rule_problems = weather_problems(outfit["items"], {"summary": day.get("summary") or {}}, wardrobe)
            rule_problems += occasion.style_problems(outfit["items"])
            if rule_problems:
                errors.append(f"{what}: " + "; ".join(rule_problems))
            for r in outfit["refs"]:
                used_on.setdefault(r, set()).add(k)
            plan[k - 1].append(outfit)

    for r, on in used_on.items():
        left = wears_left(by_ref[r])
        if left is not None and len(on) > left:
            errors.append(f"{r} is used on {len(on)} days but has wears_left {left}")
            warnings.append(f"{_label(by_ref[r])}: planned for {len(on)} days, needs a wash after {left}")
    return {"days": plan, "errors": errors, "warnings": warnings, "missing": missing}


def packing_list(plan: list[list[dict]]) -> list[dict]:
    """Every item used on the trip, once, in wardrobe order."""
    seen: dict[int, dict] = {}
    for day in plan:
        for o in day:
            for it in o["items"] + o["pack"]:
                seen.setdefault(id(it), it)
    return sort_items(list(seen.values()))


ORDER = {"outerwear": 0, "top": 1, "dress": 2, "bottom": 3, "legwear": 4, "shoes": 5, "accessory": 6}


def sort_items(items: list[dict]) -> list[dict]:
    return sorted(items, key=lambda it: ORDER.get(it.get("category"), 9))
