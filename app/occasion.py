"""Decide the dress code of the day and shortlist the clothes the AI may choose from. Pure functions (no I/O).

The model used to get the whole wardrobe and kept returning to the same few pieces whatever the plan was.
Filtering here, in code, means it cannot pick a blazer for the cinema or a graphic tee for the office."""

from __future__ import annotations

import random
import re
import unicodedata

# English + Romanian, matched on lower-case text without diacritics
_EXPLICIT_MIX = r"\b(smart|business)[ -]casual\b"
_EXPLICIT_CASUAL = r"\b(casual|lejer\w*|relaxat\w*)\b"
_EXPLICIT_ELEGANT = r"\b(elegant\w*|formal\w*|fancy|smart|dressy|festiv\w*)\b"
_HOME = r"\b(from home|at home|de acasa|acasa)\b"
_OFFICE = (r"\b(office|birou\w*|work|working|munca|serviciu|interviu\w*|interview|clients?|clienti?|business|"
           r"conferin\w*|conference)\b")
_ELEGANT = (r"\b(dinner|cina|restaurant\w*|date|wedding|nunta|botez|party|petrecere\w*|theat(re|er)|teatru\w*|"
            r"opera|gala|cocktails?|ceremon\w*|anniversary|aniversare\w*)\b")
_CASUAL = (r"\b(friends?|priet\w*|movies?|films?|filme|cinema\w*|mall\w*|coffee|cafea\w*|cafe|hang ?outs?|"
           r"hanging out|walk\w*|plimba\w*|errands?|shopping|cumparatur\w*|park|parc\w*|universit\w*|facult\w*|"
           r"course|curs\w*|school|scoala|picnic|museum|muzeu\w*|family|famili\w*|lunch|pranz\w*|brunch|market|"
           r"piata|doctor|travel\w*|concert\w*|iesire|oras)\b")
_MEETING = r"\b(meetings?|sedint\w*|intalnir\w*|presentation|prezentare\w*)\b"  # work, unless it is with friends
_SPORT = (r"\b(gym|sala|run|running|jogging|alergare|alerg|yoga|pilates|swim\w*|inot|tennis|tenis|workout|"
          r"training|antrenament\w*|fitness|sport\w*|hik\w*|drumetie)\b")
_NEGATED = r"\b(?:no|not|without|nu|fara)\s+(?:(?:too|prea|very|a|any)\s+)?\w+"

DRESS_CODES = {
    "casual": "CASUAL (friends, cinema, errands...): relaxed everyday clothes. No blazers, tailoring or office looks.",
    "office": "OFFICE: polished, professional pieces. No hoodies, graphic tees or sport clothes.",
    "elegant": "ELEGANT / going out: dressed-up pieces. No hoodies or sport clothes.",
}
_PRIORITY = ("office", "elegant", "casual")  # several activities in a day -> the first one found wins


def _norm(text: str) -> str:
    return unicodedata.normalize("NFKD", text or "").encode("ascii", "ignore").decode().lower()


def _has(pattern: str, text: str) -> bool:
    return re.search(pattern, text) is not None


def _explicit(text: str) -> str | None:
    for code, pattern in (("office", _EXPLICIT_MIX), ("casual", _EXPLICIT_CASUAL), ("elegant", _EXPLICIT_ELEGANT)):
        if _has(pattern, text):
            return code
    return None


def _classify(text: str) -> str | None:
    explicit = _explicit(text)
    if explicit:
        return explicit
    for code, pattern in (("casual", _HOME), ("office", _OFFICE), ("elegant", _ELEGANT),
                          ("casual", _CASUAL), ("office", _MEETING)):
        if _has(pattern, text):
            return code
    return None


def dress_code(activities: list[str], note: str = "") -> tuple[str | None, bool]:
    """-> ("casual" | "office" | "elegant" | None when unclear, whether sport is planned).
    A dress code written in the note ("casual hangout") beats the activities."""
    acts = [re.sub(_NEGATED, " ", _norm(a)) for a in activities if a and a.strip()]
    note = re.sub(_NEGATED, " ", _norm(note))
    sport = any(_has(_SPORT, t) for t in acts + [note])
    code = _explicit(note)
    if not code:
        found = {_classify(a) for a in acts}
        code = next((c for c in _PRIORITY if c in found), None) or _classify(note)
    if not code and (sport or not acts):  # only the gym, or nothing planned
        code = "casual"
    return code, sport


# ---------- what a garment is ----------

def _sub(item: dict) -> str:
    return (item.get("subcategory") or "").lower()


def _describe(item: dict) -> str:
    return f"{_sub(item)} {(item.get('notes') or '').lower()}"


def is_tailored(item: dict) -> bool:
    return _has(r"blazer|tweed|waistcoat|\bsuit\b", _describe(item))


def is_hoodie(item: dict) -> bool:
    return _has(r"hoodie|hooded|sweatshirt", _sub(item))


_SHORT_SLEEVED = r"short[ -]sleeve|sleeveless|t-shirt|\btee\b|tank|cami\b|halter|pinafore|strap|polo"


def needs_base(item: dict) -> bool:
    """Tops that can't be the only top (open cardigan, waistcoat...). The user doesn't wear two tops, so these
    are never suggested. Mesh tops are kept: they work under a short-sleeved dress."""
    return item.get("category") == "top" and _has(r"cardigan|waistcoat|\bvest\b|crochet", _sub(item))


def is_thin_blouse(item: dict) -> bool:
    """Fine long-sleeved top that can go under a short-sleeved dress or hoodie."""
    return (item.get("category") == "top" and (item.get("warmth_level") or 3) <= 3 and not needs_base(item)
            and not is_hoodie(item) and not _has(r"sweater|pullover|jumper|one-shoulder|cowl|longline", _describe(item))
            and not _has(_SHORT_SLEEVED, _describe(item)))


def goes_over_blouse(item: dict) -> bool:
    """Dress with short or no sleeves, or a hoodie that is cropped or short-sleeved."""
    if item.get("category") == "dress":
        return _has(_SHORT_SLEEVED, _describe(item))
    return item.get("category") == "top" and is_hoodie(item) and _has(r"crop|" + _SHORT_SLEEVED, _describe(item))


def layer_problems(items: list[dict]) -> list[str]:
    """One top (or dress), full stop. The only layering the user wears: thin blouse + short-sleeved dress/hoodie."""
    body = [i for i in items if i.get("category") in ("top", "dress")]
    if len(body) < 2:
        if body and (needs_base(body[0]) or _has(r"mesh", _sub(body[0]))):
            return [f"{_sub(body[0])} can't be worn on its own"]
        return []
    if len(body) == 2:
        a, b = body
        if (is_thin_blouse(a) and goes_over_blouse(b)) or (is_thin_blouse(b) and goes_over_blouse(a)):
            return []
    return ["only ONE top or dress, no layers; the single exception is a \"blouse\" piece under an \"over\" piece"]


def is_coat(item: dict) -> bool:
    """Real outdoor layer. A blazer or a sleeveless gilet is "outerwear" in the wardrobe but not a coat."""
    return (item.get("category") == "outerwear" and not is_tailored(item)
            and not _has(r"gilet|\bvest\b|sleeveless", _describe(item)))


def warm_coats(items: list[dict], feels_min: float) -> list[dict]:
    need = 4 if feels_min < 5 else 3
    return [i for i in items if is_coat(i) and (i.get("warmth_level") or 3) >= need]


def style_problems(items: list[dict]) -> list[str]:
    """Combinations that never work, whatever the occasion."""
    if not any(is_hoodie(i) for i in items):
        return []
    bad = [i for i in items if is_tailored(i) or (
        i.get("category") == "outerwear"
        and (_has(r"\bfur gilet|gilet|\bfur vest", _sub(i)) or "casual" not in (i.get("styles") or ["casual"])))]
    return [f"a hoodie does not go with: {', '.join(_sub(i) or i['category'] for i in bad)}"] if bad else []


def suits(item: dict, code: str | None) -> bool:
    if code is None:
        return True
    styles, cat = set(item.get("styles") or ["casual"]), item.get("category")
    if cat in ("legwear", "accessory"):
        return code == "casual" or styles != {"sport"}
    if cat == "outerwear" and is_coat(item):  # a winter coat goes over anything
        return code == "casual" or styles != {"sport"}
    if code == "casual":
        return "casual" in styles and not is_tailored(item)
    if is_hoodie(item):
        return False
    if code == "office":
        return "office" in styles or (cat == "shoes" and "elegant" in styles)
    return "elegant" in styles


# ---------- shortlist ----------

LIMITS = {"top": 16, "bottom": 10, "dress": 6, "outerwear": 6, "shoes": 8, "legwear": 5, "accessory": 8}
LAYER_TOPS = 4  # light tops kept on cold days, to go under a short-sleeved dress
MIN_PER_CATEGORY = {"top": 3, "bottom": 2, "shoes": 1}

_RO_WORDS = {"negru": "black", "neagra": "black", "alb": "white", "alba": "white", "rosu": "red", "rosie": "red",
             "albastru": "blue", "albastra": "blue", "verde": "green", "roz": "pink", "gri": "grey",
             "maro": "brown", "bej": "beige", "crem": "cream", "rochie": "dress", "rochia": "dress",
             "fusta": "skirt", "blugi": "jeans", "sacou": "blazer", "hanorac": "hoodie", "camasa": "shirt",
             "pulover": "sweater", "pantaloni": "trousers"}
_STOP = {"top", "and", "with", "the", "for", "light", "dark", "long", "short", "sleeve"}


def _tokens(text: str) -> set[str]:
    """Words, plus their singular ("blazers" -> "blazer")."""
    words = set(re.findall(r"[a-z]{3,}", text.lower()))
    return words | {w[:-1] for w in words if w.endswith("s") and not w.endswith("ss")}


def _wished_words(note: str) -> set[str]:
    words = _tokens(re.sub(_NEGATED, " ", _norm(note)))
    return {_RO_WORDS.get(w, w) for w in words} - _STOP


def _wrong_for_weather(item: dict, summary: dict) -> bool:
    cat, warmth = item.get("category"), item.get("warmth_level") or 3
    feels_min, temp_max = summary.get("feels_min", summary.get("temp_min")), summary.get("temp_max")
    if temp_max is not None and temp_max >= 27 and cat != "shoes":
        return warmth >= (4 if cat in ("bottom", "dress") else 3)
    if feels_min is None:
        return False
    if cat == "shoes":
        return (feels_min < 12 and _has(r"sandal|flip|espadrille", _sub(item))) or (feels_min < 5 and warmth < 2)
    if feels_min < 8 and cat in ("top", "dress"):
        return warmth < 3
    if feels_min < 8 and cat == "legwear":
        return warmth < 4
    return False


def shortlist(items: list[dict], code: str | None, sport: bool = False, summary: dict | None = None,
              note: str = "", suggested: dict[str, int] | None = None,
              rng: random.Random | None = None) -> list[dict]:
    """The pieces the AI may choose from: right for the occasion, then for the weather, then those it has
    suggested least in the last days, then at random. Sport pieces that are only there to be packed for the
    gym get `_pack_only`."""
    summary, suggested, rng = summary or {}, suggested or {}, rng or random.Random()
    words = _wished_words(note)

    def asked_for(i: dict) -> bool:  # "I want to wear a blazer" beats the dress code
        return bool(_tokens(f"{_sub(i)} {i['category']}") & words)

    def rank(i: dict):
        wished = asked_for(i) or bool(_tokens(i.get("color") or "") & words)
        return (not wished, _wrong_for_weather(i, summary), suggested.get(i["id"], 0) + bool(i.get("_recent")))

    has_separates = {"top", "bottom"} <= {i["category"] for i in items}
    out = []
    for cat, limit in LIMITS.items():
        group = [i for i in items if i["category"] == cat]
        rng.shuffle(group)
        ok = [i for i in group if suits(i, code) or asked_for(i)]
        need = MIN_PER_CATEGORY.get(cat, 1 if cat == "dress" and not has_separates else 0)
        if len(ok) < need:  # nothing suitable in the wardrobe: better something than nothing
            have = {i["id"] for i in ok}
            ok += [i for i in group if i["id"] not in have][: need - len(ok)]
        ok.sort(key=rank)
        chosen = ok[:limit]
        if cat == "top":
            light = [i for i in ok[limit:] if is_thin_blouse(i)][:LAYER_TOPS] if summary.get("feels_min", 99) < 8 else []
            chosen = ok[: limit - len(light)] + light
        if cat == "shoes":  # sandals or canvas shoes in winter only if there is nothing else
            chosen = [i for i in chosen if not _wrong_for_weather(i, summary)] or chosen
        out += chosen
        if sport and cat in ("top", "bottom", "shoes"):
            have = {i["id"] for i in chosen}
            extra = [i for i in group if "sport" in (i.get("styles") or []) and i["id"] not in have][:3]
            out += [{**i, "_pack_only": True} for i in extra]
    return out
