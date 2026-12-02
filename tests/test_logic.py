import json

from app import laundry, outfits, weather
from app.ai import parse_json
from app.models import GarmentTags


def item(i, cat, **kw):
    return {"id": f"uuid-{i}", "category": cat, "subcategory": kw.get("sub", cat), "color": "navy",
            "pattern": "solid", "warmth_level": kw.get("warmth", 3), "styles": ["casual"],
            "waterproof": kw.get("waterproof", False), "_recent": kw.get("recent", False)}


WARDROBE = [item(1, "top"), item(2, "top"), item(3, "bottom"), item(4, "shoes"),
            item(5, "outerwear", waterproof=True), item(6, "dress"), item(7, "accessory", recent=True)]


# ---------- laundry ----------

def test_wear_marks_dirty_at_threshold():
    assert laundry.apply_wear({"wears_since_wash": 0, "wash_after": 2}) == {"wears_since_wash": 1, "is_clean": True}
    assert laundry.apply_wear({"wears_since_wash": 1, "wash_after": 2}) == {"wears_since_wash": 2, "is_clean": False}
    assert laundry.apply_wear({"wears_since_wash": None, "wash_after": 1})["is_clean"] is False


def test_wash_resets():
    assert laundry.apply_wash() == {"wears_since_wash": 0, "is_clean": True}


# ---------- outfit refs / validation ----------

def test_build_refs_short_ids_and_flags():
    compact, by_ref = outfits.build_refs(WARDROBE)
    assert [c["ref"] for c in compact] == [f"i{n}" for n in range(1, 8)]
    assert by_ref["i3"]["id"] == "uuid-3"
    assert compact[4]["waterproof"] is True and "waterproof" not in compact[0]
    assert compact[6]["recent"] is True
    assert "id" not in compact[0]  # UUIDs never sent to the model


def test_validate_ok_combinations():
    _, by_ref = outfits.build_refs(WARDROBE)
    assert outfits.validate_outfit(["i1", "i3", "i4"], by_ref) == []
    assert outfits.validate_outfit(["i1", "i2", "i3", "i4", "i5", "i7"], by_ref) == []  # layered top + coat
    assert outfits.validate_outfit(["i6", "i4"], by_ref) == []  # dress + shoes


def test_validate_rejects_bad_outfits():
    _, by_ref = outfits.build_refs(WARDROBE)
    assert any("shoes" in p for p in outfits.validate_outfit(["i1", "i3"], by_ref))
    assert any("top + bottom" in p for p in outfits.validate_outfit(["i1", "i4"], by_ref))
    assert any("unknown" in p for p in outfits.validate_outfit(["i1", "i3", "i4", "i99"], by_ref))
    assert any("twice" in p for p in outfits.validate_outfit(["i1", "i1", "i3", "i4"], by_ref))


def test_check_outfits_splits_valid_and_errors():
    _, by_ref = outfits.build_refs(WARDROBE)
    raw = {"outfits": [
        {"name": "A", "items": ["i1", "i3", "i4"], "explanation": "ok"},
        {"name": "B", "items": ["i1", "i3"], "explanation": "no shoes"},
        {"name": "C", "items": ["i3", "i1", "i4"], "explanation": "duplicate of A"},
        {"name": "D", "items": ["i6", "i4", "i5"], "explanation": "dress"},
    ]}
    valid, errors, _ = outfits.check_outfits(raw, by_ref)
    assert [v["name"] for v in valid] == ["A", "D"]
    assert valid[0]["items"][0]["id"] == "uuid-1"
    assert len(errors) == 2 and "duplicate" in errors[1]


def test_check_outfits_bad_shape():
    valid, errors, _ = outfits.check_outfits({"foo": 1}, {})
    assert valid == [] and errors


def test_prompt_contains_context_but_not_uuids():
    compact, _ = outfits.build_refs(WARDROBE)
    wx = {"label": "Bucharest", "date": "2026-12-02", "summary": {"temp_min": 2, "temp_max": 9},
          "hours": [{"hour": h, "temp": 5, "feels": 3, "precip_prob": 50, "desc": "rain"} for h in range(6, 24)]}
    p = outfits.build_outfit_prompt(compact, wx, [{"time": "09:00-17:00", "activity": "office"}], "feeling cold", 3)
    assert "Bucharest" in p and "office" in p and "feeling cold" in p and "Create 3" in p
    assert "uuid-" not in p


def test_sort_items_order():
    out = outfits.sort_items([item(1, "shoes"), item(2, "top"), item(3, "outerwear"), item(4, "bottom")])
    assert [i["category"] for i in out] == ["outerwear", "top", "bottom", "shoes"]


# ---------- weather ----------

FORECAST = {
    "hourly": {
        "time": [f"2026-12-02T{h:02d}:00" for h in range(24)] + [f"2026-12-03T{h:02d}:00" for h in range(24)],
        "temperature_2m": [float(h) for h in range(24)] * 2,
        "apparent_temperature": [float(h) - 2 for h in range(24)] * 2,
        "precipitation_probability": [80 if 17 <= h <= 19 else 10 for h in range(24)] * 2,
        "precipitation": [0.0] * 48,
        "weather_code": [61 if 17 <= h <= 19 else 2 for h in range(24)] * 2,
        "wind_speed_10m": [10.0] * 48,
    }
}


def test_today_hours_filters_day_and_window():
    rows = weather.today_hours(FORECAST)
    assert rows[0]["hour"] == 6 and rows[-1]["hour"] == 23 and len(rows) == 18
    assert rows[12]["desc"] == "light rain" and rows[0]["desc"] == "partly cloudy"


def test_summarize():
    s = weather.summarize(weather.today_hours(FORECAST))
    assert s["temp_min"] == 6 and s["temp_max"] == 23 and s["feels_min"] == 4
    assert s["precip_prob_max"] == 80 and s["rain_hours"] == [17, 18, 19]


def test_parse_slot_hours():
    assert weather.parse_slot_hours("09:00-17:00") == (9, 17)
    assert weather.parse_slot_hours("18:30") == (18, 20)
    assert weather.parse_slot_hours("all day") is None
    assert weather.parse_slot_hours("22-02") == (22, 22)


def test_slot_weather():
    rows = weather.today_hours(FORECAST)
    sw = weather.slot_weather(rows, "17:00-19:00")
    assert sw["temp_min"] == 17 and sw["precip_prob_max"] == 80


# ---------- AI parsing ----------

def test_parse_json_tolerates_fences():
    assert parse_json('```json\n{"a": 1}\n```') == {"a": 1}
    assert parse_json('Here you go: {"outfits": []} hope it helps') == {"outfits": []}


def test_garment_tags_normalises_model_output():
    t = GarmentTags.model_validate({"category": "Jeans", "warmth_level": "4.4", "styles": "Office, party", "waterproof": False})
    assert t.category == "bottom" and t.warmth_level == 4 and t.styles == ["office"]
    t2 = GarmentTags.model_validate({"category": "spaceship", "warmth_level": 9, "styles": []})
    assert t2.category == "top" and t2.warmth_level == 5 and t2.styles == ["casual"]
    json.dumps(t2.model_dump())


def test_legwear_rules():
    w = WARDROBE + [item(8, "legwear", sub="tights"), item(9, "legwear", sub="knee socks")]
    _, by_ref = outfits.build_refs(w)
    assert outfits.validate_outfit(["i6", "i8", "i4"], by_ref) == []  # dress + tights + shoes
    assert any("legwear" in p for p in outfits.validate_outfit(["i6", "i8", "i9", "i4"], by_ref))
    order = [i["category"] for i in outfits.sort_items([item(1, "shoes"), item(2, "legwear"), item(3, "bottom")])]
    assert order == ["bottom", "legwear", "shoes"]
    assert GarmentTags.model_validate({"category": "Pantyhose"}).category == "legwear"


def wx(tmin, tmax, feels_min, rain_hours=()):
    return {"summary": {"temp_min": tmin, "temp_max": tmax, "feels_min": feels_min, "rain_hours": list(rain_hours)}}


TUNE = [item(1, "top", sub="t-shirt", warmth=1), item(2, "top", sub="turtleneck", warmth=3),
        item(3, "bottom", sub="jeans"), item(4, "bottom", sub="mini skirt", warmth=2),
        item(5, "shoes", sub="sneakers"), item(6, "shoes", sub="boots", waterproof=True),
        item(7, "outerwear", sub="coat", warmth=5), item(8, "legwear", sub="sheer tights", warmth=1),
        item(9, "legwear", sub="wool tights", warmth=5), item(10, "dress", sub="sundress", warmth=1)]


def probs(refs, weather):
    _, by_ref = outfits.build_refs(TUNE)
    return outfits.weather_problems([by_ref[r] for r in refs], weather, TUNE)


def test_weather_rules_cold():
    assert any("outerwear" in p for p in probs(["i1", "i3", "i5"], wx(2, 6, -1)))
    assert any("bare legs" in p for p in probs(["i2", "i4", "i6", "i7"], wx(2, 6, -1)))
    assert any("warmest" in p for p in probs(["i2", "i4", "i8", "i6", "i7"], wx(2, 6, -1)))
    assert probs(["i2", "i4", "i9", "i6", "i7"], wx(2, 6, -1)) == []
    assert any("only goes with" in p for p in probs(["i2", "i3", "i9", "i6", "i7"], wx(2, 6, -1)))


def test_weather_rules_hot_and_rain():
    hot = wx(24, 33, 24)
    assert any("turtleneck" in p for p in probs(["i2", "i3", "i5"], hot))
    assert any("no legwear" in p for p in probs(["i10", "i8", "i5"], hot))
    assert probs(["i10", "i5"], hot) == []
    assert any("waterproof" in p for p in probs(["i1", "i3", "i5"], wx(15, 20, 15, rain_hours=[17])))
    assert probs(["i1", "i3", "i6"], wx(15, 20, 15, rain_hours=[17])) == []


def test_pack_parsed_and_rule_breakers_kept_aside():
    _, by_ref = outfits.build_refs(TUNE)
    raw = {"outfits": [
        {"name": "Ok", "items": ["i2", "i3", "i6", "i7"], "pack": ["i1", "i5", "i99", "i3"]},
        {"name": "Cold legs", "items": ["i2", "i4", "i6", "i7"]},
    ]}
    valid, errors, bad = outfits.check_outfits(raw, by_ref, wx(2, 6, -1))
    assert [v["name"] for v in valid] == ["Ok"]
    assert [p["subcategory"] for p in valid[0]["pack"]] == ["t-shirt", "sneakers"]  # unknown + duplicate dropped
    assert [b["name"] for b in bad] == ["Cold legs"] and "bare legs" in errors[0]


def test_rate_limit_wait_parsing():
    from app.ai import rate_limit_wait
    assert rate_limit_wait("Please try again in 420ms.") == 0.42
    assert rate_limit_wait("Please try again in 7.5s. Need more") == 7.5
    assert rate_limit_wait("try again in 1m2.5s") == 62.5
    assert rate_limit_wait("something else") is None


def test_default_wash_after():
    from app.models import default_wash_after
    assert default_wash_after("shoes") == 15 and default_wash_after("outerwear") == 10
    assert default_wash_after("top") == 2 and default_wash_after("legwear") == 1


def test_wash_never_stays_clean():
    out = laundry.apply_wear({"wears_since_wash": 41, "wash_after": 0})
    assert out == {"wears_since_wash": 42, "is_clean": True}


def test_accessories_default_never():
    from app.models import default_wash_after
    assert default_wash_after("accessory") == 0
