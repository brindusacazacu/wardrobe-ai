TAG_SYSTEM = """You are a fashion cataloguing assistant. You look at ONE photo of ONE garment or accessory
and describe it for a wardrobe database. Answer ONLY with a JSON object, no prose."""

TAG_USER = """Describe the main clothing item in this photo. Return JSON with exactly these keys:
{
  "category": one of "top" | "bottom" | "dress" | "outerwear" | "shoes" | "legwear" | "accessory",
  "subcategory": short noun, e.g. "t-shirt", "shirt", "sweater", "hoodie", "jeans", "chinos", "skirt",
                 "blazer", "trench coat", "puffer jacket", "sneakers", "ankle boots", "tights", "knee socks", "scarf", "bag",
  "color": main color(s) in plain English, e.g. "navy", "cream and black",
  "pattern": "solid" | "striped" | "checked" | "floral" | "print" | "other",
  "warmth_level": integer 1-5 (1 = very light summer piece, 3 = mid-season, 5 = heavy winter piece),
  "styles": array with one or more of "casual", "office", "sport", "elegant",
  "waterproof": true only if clearly rain-proof (rain jacket, rubber/leather boots, trench),
  "notes": max 12 words about fabric or fit, e.g. "chunky knit wool, oversized"
}
Rules: "top" = anything worn on the torso under a coat (incl. sweaters, cardigans, shirts).
"outerwear" = jackets, coats, blazers worn as the outer layer. "dress" also covers jumpsuits.
"legwear" = tights, pantyhose, stockings, knee-high socks (NOT leggings, which are a "bottom").
For legwear, warmth follows thickness: sheer 15-20 den = 1, 40-60 den = 2-3, opaque/wool/thermal 80+ den = 4-5."""


OUTFIT_SYSTEM = """You are a personal stylist. You build complete, wearable outfits ONLY from the user's
wardrobe list. You never invent items. You answer ONLY with a JSON object."""

OUTFIT_RULES = """Rules:
1. Every outfit = (one "top" + one "bottom") OR one "dress", plus exactly one "shoes".
   You may add one second "top" as a layer (e.g. shirt + sweater), at most one "outerwear", at most one
   "legwear", and accessories.
2. Dress for the WHOLE day: cover the coldest "feels like" temperature of the day, and use layers
   that can be removed when the spread between min and max is more than 8°C.
   Rough guide by coldest feels-like temp: >=24°C light pieces (warmth 1-2), 16-23°C warmth 2-3,
   8-15°C warmth 3-4 + light outerwear, <8°C warmth 4-5 + warm outerwear.
   If the coldest feels-like temperature is below 12°C, EVERY outfit must include an "outerwear" item
   (when the wardrobe has one).
   Legwear goes only with a skirt, shorts or a dress (never with trousers or jeans). When an outfit has a
   skirt, shorts or a dress and the coldest feels-like temperature is below 15°C, it MUST include legwear
   (when the wardrobe has some); below 5°C choose the warmest legwear available.
3. If rain probability >= 40% at any time the user is outside, prefer waterproof outerwear and shoes.
4. Respect the dress code of every activity (office -> office/elegant pieces; gym -> sport;
   dinner out -> smart or elegant). If activities conflict, choose versatile pieces and explain.
5. Colors must work together (neutrals + max one or two accent colors; avoid clashing patterns).
6. Avoid items marked "recent": true unless there is no alternative.
7. The outfits must be clearly different from each other (not just one swapped accessory)."""

OUTFIT_FORMAT = """Return JSON exactly like:
{"outfits": [
  {"name": "short catchy name", "items": ["i3", "i12", "i7"], "explanation": "2-3 sentences: why it fits the weather and the activities, and any layering tip."}
]}
Use only item refs from the wardrobe list (the "ref" field)."""
