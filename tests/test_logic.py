import json

from app import laundry, occasion, outfits, weather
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
        {"name": "E", "items": ["i1", "i3", "i4", "i5", "i7"], "explanation": "A + coat + accessory"},
        {"name": "F", "items": ["i2", "i3", "i4"], "explanation": "other top: new outfit"},
    ]}
    valid, errors, _ = outfits.check_outfits(raw, by_ref)
    assert [v["name"] for v in valid] == ["A", "D", "F"]
    assert valid[0]["items"][0]["id"] == "uuid-1"
    assert len(errors) == 3 and "same top/bottom/dress" in errors[1] and "same top/bottom/dress" in errors[2]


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
    # typed on a phone number pad, which has no ":" or "-"
    assert weather.parse_slot_hours("16.00,20.00") == (16, 20)
    assert weather.parse_slot_hours("16,20") == (16, 20)
    assert weather.parse_slot_hours("1600 2000") == (16, 20)
    assert weather.parse_slot_hours("9.30 - 11") == (9, 11)
    assert weather.parse_slot_hours("25:00") is None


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
        {"name": "No coat", "items": ["i2", "i4", "i6"]},
    ]}
    valid, errors, bad = outfits.check_outfits(raw, by_ref, wx(2, 6, -1))
    assert [v["name"] for v in valid] == ["Ok"]
    assert [p["subcategory"] for p in valid[0]["pack"]] == ["t-shirt", "sneakers"]  # unknown + duplicate dropped
    assert [b["name"] for b in bad] == ["No coat"] and "coat" in errors[0]
    assert "wool tights" in [i["subcategory"] for i in bad[0]["items"]]  # bare legs fixed in code


def test_legwear_repaired_and_outfits_filled_up():
    _, by_ref = outfits.build_refs(TUNE)
    raw = {"outfits": [{"name": "Trousers", "items": ["i2", "i3", "i9", "i6", "i7"]}]}
    valid, _, _ = outfits.check_outfits(raw, by_ref, wx(2, 6, -1))
    assert "legwear" not in [i["category"] for i in valid[0]["items"]]
    look = lambda *refs: {"items": [by_ref[r] for r in refs]}  # noqa: E731
    out = outfits.fill_up([look("i2", "i3", "i6")], [look("i1", "i3", "i6"), look("i10", "i6")], 3)
    assert len(out) == 2 and out[1]["items"][0]["category"] == "dress"  # the one sharing jeans is skipped


def test_rate_limit_wait_parsing():
    from app.ai import rate_limit_wait
    assert rate_limit_wait("Please try again in 420ms.") == 0.42
    assert rate_limit_wait("Please try again in 7.5s. Need more") == 7.5
    assert rate_limit_wait("try again in 1m2.5s") == 62.5
    assert rate_limit_wait("something else") is None
    assert rate_limit_wait("Please try again in 12m0.576s.") == 720.576
    assert rate_limit_wait("Please try again in 1h2m3s.") == 3723
    assert rate_limit_wait("Please try again in 5m.") == 300


def test_rate_limit_message_names_the_limit():
    from app.ai import rate_limit_message
    daily = ("Rate limit reached for model `m` on tokens per day (TPD): Limit 200000, Used 199090, "
             "Requested 2578. Please try again in 12m0.576s.")
    assert rate_limit_message(daily) == "Daily AI limit reached (free plan). Please try again in ~13 min."
    assert rate_limit_message("on requests per day (RPD) ... try again in 1h2m3s") ==         "Daily AI limit reached (free plan). Please try again in ~1 h 3 min."
    assert rate_limit_message("on tokens per minute (TPM) ... try again in 7.5s") ==         "The AI is busy (free plan limit). Please try again in a minute."


def test_default_wash_after():
    from app.models import default_wash_after
    assert default_wash_after("shoes") == 15 and default_wash_after("outerwear") == 10
    assert default_wash_after("top") == 2 and default_wash_after("legwear") == 1
    assert default_wash_after("bottom") == 5


def test_wash_never_stays_clean():
    out = laundry.apply_wear({"wears_since_wash": 41, "wash_after": 0})
    assert out == {"wears_since_wash": 42, "is_clean": True}


def test_accessories_default_never():
    from app.models import default_wash_after
    assert default_wash_after("accessory") == 0


# ---------- trips ----------

def _day(feels_min=10, rain=False, estimate=False):
    return {"date": "2026-12-10", "estimate": estimate,
            "summary": {"temp_min": feels_min, "temp_max": feels_min + 5, "feels_min": feels_min,
                        "conditions": "overcast", "rain_hours": [9] if rain else []}}


def test_wears_left():
    assert outfits.wears_left({"wash_after": 2, "wears_since_wash": 1}) == 1
    assert outfits.wears_left({"wash_after": 0}) is None
    assert outfits.wears_left({"wash_after": None, "wears_since_wash": 0}) == 2


def test_build_refs_with_wears():
    items = [dict(WARDROBE[0], wash_after=3, wears_since_wash=1), dict(WARDROBE[6], wash_after=0)]
    compact, _ = outfits.build_refs(items, with_wears=True)
    assert compact[0]["wears_left"] == 2 and "wears_left" not in compact[1]
    assert "wears_left" not in outfits.build_refs(items)[0][0]


def test_trip_prompt():
    compact, _ = outfits.build_refs(WARDROBE)
    p = outfits.build_trip_prompt(compact, "Cluj", [_day(rain=True), _day(estimate=True)], "beach", per_day=2)
    assert "2-day trip to Cluj" in p and "evening outfit" in p and "beach" in p
    assert '"rain": true' in p and '"estimate": true' in p and "exactly 2 outfit(s)" in p


def test_check_trip_keeps_rule_breakers_and_counts_wears():
    items = [dict(i, wash_after=2, wears_since_wash=0) for i in WARDROBE]
    _, by_ref = outfits.build_refs(items)
    days = [_day(feels_min=5), _day(feels_min=5), _day(feels_min=5)]
    raw = {"days": [
        {"day": 1, "outfits": [{"name": "A", "items": ["i1", "i3", "i4", "i5"]}]},
        {"day": 2, "outfits": [{"name": "B", "items": ["i2", "i3", "i4"]}]},  # no coat at 5 degrees
        {"day": 3, "outfits": [{"name": "C", "items": ["i1", "i3"]}]},  # no shoes -> unusable
    ]}
    res = outfits.check_trip(raw, by_ref, days)
    assert [len(d) for d in res["days"]] == [1, 1, 0] and res["missing"] == 1
    assert any("day 2" in e and "outerwear" in e for e in res["errors"])
    assert any(e.startswith("day 3:") for e in res["errors"])
    assert not res["warnings"]  # bottom i3 used on 2 days, wash_after 2: fine
    pack = outfits.packing_list(res["days"])
    assert [i["id"] for i in pack] == ["uuid-5", "uuid-1", "uuid-2", "uuid-3", "uuid-4"]


def test_check_trip_wear_limit_and_missing_day():
    items = [dict(i, wash_after=1) for i in WARDROBE]
    _, by_ref = outfits.build_refs(items)
    raw = {"days": [{"day": 1, "outfits": [{"name": "A", "items": ["i1", "i3", "i4"]}]},
                    {"day": 2, "outfits": [{"name": "B", "items": ["i2", "i3", "i4"]}]}]}
    res = outfits.check_trip(raw, by_ref, [_day(20), _day(20), _day(20)])
    assert res["missing"] == 1 and "day 3: missing" in res["errors"]
    assert len(res["warnings"]) == 2  # bottom and shoes each planned for 2 days with 1 wear left
    assert outfits.check_trip({"x": 1}, by_ref, [_day()])["missing"] == 1


def test_trip_weather_split_and_last_year():
    from datetime import date, timedelta
    days = [date(2026, 12, 1) + timedelta(days=k) for k in range(20)]
    near, far = weather.split_days(days, today=date(2026, 12, 1))
    assert len(near) == 16 and far[0] == date(2026, 12, 17)
    assert weather.last_year(date(2028, 2, 29)) == date(2027, 2, 28)


def test_get_trip_uses_forecast_and_archive(monkeypatch):
    from datetime import date, timedelta
    calls = []

    def fake_fetch(url, lat, lon, start, end, hourly):
        calls.append((url, start, end))
        days = [start + timedelta(days=k) for k in range((end - start).days + 1)]
        times = [f"{d.isoformat()}T{h:02d}:00" for d in days for h in range(24)]
        n = len(times)
        return {"hourly": {"time": times, "temperature_2m": [10.0] * n, "apparent_temperature": [8.0] * n,
                           "precipitation": [0.0] * n, "weather_code": [3] * n, "wind_speed_10m": [5.0] * n}}

    monkeypatch.setattr(weather, "_fetch_range", fake_fetch)
    t = weather.get_trip(1.0, 2.0, None, date(2026, 12, 14), 5, today=date(2026, 12, 1))
    assert [d["estimate"] for d in t["days"]] == [False, False, False, True, True]
    assert t["days"][0]["summary"]["feels_min"] == 8
    assert calls[1][0] == weather.ARCHIVE_URL and calls[1][1] == date(2025, 12, 17)


# ---------- dress code + shortlist ----------

def test_dress_code_follows_the_plan():
    code = occasion.dress_code
    assert code(["meeting with friends"]) == ("casual", False)
    assert code(["meeting in a mall"])[0] == "casual"
    assert code(["meeting"])[0] == "office" and code(["birou"])[0] == "office" and code(["ședință"])[0] == "office"
    assert code(["ieșire la film"])[0] == "casual" and code(["dinner out"])[0] == "elegant"
    assert code(["office", "dinner out"])[0] == "office"
    assert code(["meeting"], "Going to the movie Doomsday, casual hangout")[0] == "casual"
    assert code(["office"], "not too casual")[0] == "office"
    assert code(["gym"]) == ("casual", True) and code(["office", "gym"]) == ("office", True)
    assert code([])[0] == "casual" and code(["something odd"])[0] is None


def piece(i, cat, sub, styles, warmth=3, **kw):
    return {**item(i, cat, sub=sub, warmth=warmth), "styles": styles, **kw}


def test_shortlist_filters_by_occasion():
    w = [piece(n, "top", "t-shirt", ["casual"], 1) for n in range(5)]
    w += [piece(10 + n, "top", "shirt", ["office"]) for n in range(5)]
    w += [piece(20, "bottom", "jeans", ["casual"]), piece(21, "bottom", "jeans", ["casual"]),
          piece(22, "bottom", "trousers", ["office"]), piece(23, "bottom", "skirt", ["office"]),
          piece(30, "outerwear", "blazer", ["office", "casual"]), piece(40, "shoes", "boots", ["casual", "elegant"]),
          piece(41, "shoes", "running shoes", ["sport"])]
    subs = lambda *a, **k: {i["subcategory"] for i in occasion.shortlist(w, *a, **k)}  # noqa: E731
    assert subs("casual") == {"t-shirt", "jeans", "boots"}
    assert subs("office") == {"shirt", "trousers", "skirt", "blazer", "boots"}
    assert "blazer" in subs("casual", note="I want to wear a blazer")
    assert "blazer" not in subs("casual", note="no blazer please")
    gym = occasion.shortlist(w, "office", sport=True)
    assert [i["subcategory"] for i in gym if i.get("_pack_only")] == ["running shoes"]
    _, by_ref = outfits.build_refs(gym)
    ref = {i["id"]: r for r, i in by_ref.items()}
    look = {"items": [ref["uuid-10"], ref["uuid-22"], ref["uuid-41"]]}
    assert any("pack" in p for p in outfits.parse_outfit(look, by_ref, "x")[1])


def test_shortlist_prefers_what_was_not_suggested_and_keeps_wishes():
    w = [piece(n, "top", "sweater", ["casual"], color="blue" if n == 0 else "grey") for n in range(40)]
    w += [piece(50, "bottom", "jeans", ["casual"]), piece(60, "shoes", "boots", ["casual"])]
    suggested = {f"uuid-{n}": 1 for n in range(20)}
    ids = {i["id"] for i in occasion.shortlist(w, "casual", suggested=suggested)}
    assert not ids & set(suggested)
    wished = occasion.shortlist(w, "casual", suggested=suggested, note="something blue")
    assert "uuid-0" in {i["id"] for i in wished}


def test_shortlist_falls_back_when_nothing_suits():
    w = [piece(1, "top", "t-shirt", ["casual"]), piece(2, "bottom", "jeans", ["casual"]),
         piece(3, "shoes", "sneakers", ["casual"])]
    assert len(occasion.shortlist(w, "elegant")) == 3


def test_blazer_is_never_required_as_a_coat():
    blazer = piece(1, "outerwear", "blazer", ["office"])
    gilet = piece(2, "outerwear", "faux fur gilet", ["casual"])
    coat = piece(3, "outerwear", "wool coat", ["casual"], 5)
    look = [piece(4, "top", "sweater", ["casual"], 4), piece(5, "bottom", "jeans", ["casual"]),
            piece(6, "shoes", "boots", ["casual"])]
    cold = wx(-1, 3, -5)
    assert outfits.weather_problems(look, cold, look + [blazer, gilet]) == []
    assert any("coat" in p for p in outfits.weather_problems(look + [blazer], cold, look + [blazer, coat]))
    assert outfits.weather_problems(look + [coat], cold, look + [blazer, coat]) == []


def test_hoodie_clashes_with_blazer_and_fur_gilet():
    hoodie = piece(1, "top", "hoodie", ["casual"])
    assert occasion.style_problems([hoodie, piece(2, "outerwear", "faux fur gilet", ["casual"])])
    assert occasion.style_problems([hoodie, piece(2, "outerwear", "blazer", ["casual"])])
    assert not occasion.style_problems([hoodie, piece(2, "outerwear", "parka", ["casual"])])


def test_patterns_do_not_mix():
    striped = piece(1, "top", "t-shirt", ["casual"], pattern="striped")
    dotted = piece(2, "bottom", "skirt", ["casual"], pattern="dotted")
    plain = piece(3, "bottom", "jeans", ["casual"])
    assert occasion.style_problems([striped, dotted])
    assert not occasion.style_problems([striped, plain])
    assert not occasion.style_problems([striped, piece(4, "accessory", "scarf", ["casual"], pattern="checked")])


def test_clashing_colors():
    brown_trousers = piece(1, "bottom", "trousers", ["casual"], color="dark brown")
    assert occasion.style_problems([brown_trousers, piece(2, "top", "sweater", ["casual"], color="light blue")])
    assert occasion.style_problems([piece(3, "top", "shirt", ["casual"], color="red"),
                                    piece(4, "bottom", "skirt", ["casual"], color="hot pink")])
    # jeans are a neutral, a camel coat over navy is a classic, muted shades are not the bright ones
    assert not occasion.style_problems([piece(5, "top", "sweater", ["casual"], color="brown"),
                                        piece(6, "bottom", "jeans", ["casual"], color="blue")])
    assert not occasion.style_problems([brown_trousers, piece(7, "top", "shirt", ["casual"], color="cream"),
                                        piece(8, "outerwear", "coat", ["casual"], color="navy")])
    assert not occasion.style_problems([piece(9, "top", "shirt", ["casual"], color="red"),
                                        piece(10, "bottom", "trousers", ["casual"], color="olive green")])
    assert not occasion.style_problems([piece(11, "top", "shirt", ["casual"], color="navy and white"),
                                        piece(12, "bottom", "trousers", ["casual"], color="light blue")])


def test_at_most_two_accent_colors():
    look = [piece(1, "top", "shirt", ["casual"], color="yellow"), piece(2, "bottom", "skirt", ["casual"], color="green"),
            piece(3, "outerwear", "jacket", ["casual"], color="purple")]
    assert any("too many colors" in p for p in occasion.style_problems(look))
    look[2] = piece(3, "outerwear", "jacket", ["casual"], color="black")
    assert not occasion.style_problems(look)


def test_outfits_must_not_share_tops_or_repeat_recent_ones():
    w = [piece(n, "top", "sweater", ["casual"]) for n in range(6)]
    w += [piece(10 + n, "bottom", "jeans", ["casual"]) for n in range(6)] + [piece(20, "shoes", "boots", ["casual"])]
    _, by_ref = outfits.build_refs(w)
    raw = {"outfits": [{"name": "A", "items": ["i1", "i7", "i13"]}, {"name": "B", "items": ["i1", "i8", "i13"]},
                       {"name": "C", "items": ["i3", "i9", "i13"]}]}
    valid, errors, _ = outfits.check_outfits(raw, by_ref, recent={frozenset({"uuid-2", "uuid-12"})})
    assert [v["name"] for v in valid] == ["A"]
    assert "already used" in errors[0] and "already suggested" in errors[1]


def test_one_top_except_blouse_under_short_sleeves():
    w = [piece(1, "top", "turtleneck sweater", ["casual"], 4), piece(2, "top", "sweater", ["casual"], 4),
         piece(3, "top", "turtleneck", ["casual"], 3, notes="fine knit, long sleeves"),
         piece(4, "top", "t-shirt", ["casual"], 1),
         piece(5, "top", "hoodie", ["casual"], 3, notes="kangaroo pocket"),
         piece(6, "top", "hoodie", ["casual"], 3, notes="cropped, drawstring hem"),
         piece(7, "top", "hooded t-shirt", ["casual"], 1, notes="short sleeves"),
         piece(8, "top", "cardigan", ["casual"], 3),
         piece(9, "dress", "shirt dress", ["casual"], 2, notes="short sleeves, neck tie"),
         piece(10, "dress", "wrap dress", ["casual"], 2, notes="deep V, long sleeves"),
         piece(11, "bottom", "jeans", ["casual"]), piece(12, "shoes", "boots", ["casual"])]
    compact, by_ref = outfits.build_refs(w)
    ok = lambda *r: outfits.parse_outfit({"items": [*r, "i12"]}, by_ref, "x")[0] is not None  # noqa: E731
    assert ok("i1", "i11") and ok("i9") and ok("i10")
    assert ok("i3", "i9") and ok("i3", "i6", "i11") and ok("i3", "i7", "i11")  # the exception
    for pair in (("i1", "i2"), ("i3", "i2"), ("i4", "i5"), ("i3", "i5"), ("i3", "i8"), ("i4", "i6")):
        assert not ok(*pair, "i11"), pair
    assert not ok("i3", "i10") and not ok("i2", "i9") and not ok("i8", "i11")
    table = outfits.wardrobe_table(compact)
    assert "|blouse" in table and "|over" in table


# ---------- planning another day ----------

def test_get_day_uses_that_days_forecast(monkeypatch):
    from datetime import date, timedelta
    calls = []

    def fake_fetch(url, lat, lon, start, end, hourly):
        calls.append((url, start, end))
        days = [start - timedelta(days=1), start, start + timedelta(days=1)]  # neighbours must be ignored
        times = [f"{d.isoformat()}T{h:02d}:00" for d in days for h in range(24)]
        temps = [20.0 if t.startswith(start.isoformat()) else -5.0 for t in times]
        n = len(times)
        return {"hourly": {"time": times, "temperature_2m": temps, "apparent_temperature": temps,
                           "precipitation_probability": [10] * n, "precipitation": [0.0] * n,
                           "weather_code": [0] * n, "wind_speed_10m": [5.0] * n}}

    monkeypatch.setattr(weather, "_fetch_range", fake_fetch)
    d = weather.get_day(1.0, 2.0, None, date(2026, 12, 24))
    assert calls == [(weather.FORECAST_URL, date(2026, 12, 24), date(2026, 12, 24))]
    assert d["date"] == "2026-12-24" and d["hours"][0]["hour"] == 6 and len(d["hours"]) == 18
    assert d["summary"]["temp_min"] == 20

    monkeypatch.setattr(weather, "_fetch_range", lambda *a: {"hourly": {"time": []}})
    try:
        weather.get_day(1.0, 2.0, None, date(2026, 12, 24))
        raise AssertionError("expected ValueError")
    except ValueError as e:
        assert "No forecast" in str(e)


def test_prompt_names_the_day():
    compact, _ = outfits.build_refs(WARDROBE)
    p = outfits.build_outfit_prompt(compact, {"label": "X", "hours": []}, [], when="2026-12-24")
    assert "outfits for 2026-12-24" in p and "MUST INCLUDE" not in p


# ---------- outfits around one chosen piece ----------

ANCHOR_W = [piece(1, "top", "sweater", ["casual"], 4), piece(2, "top", "turtleneck", ["casual"], 3),
            piece(3, "top", "shirt", ["casual"], 2, notes="long sleeves"),
            piece(4, "bottom", "jeans", ["casual"]), piece(5, "bottom", "midi skirt", ["casual"]),
            piece(6, "bottom", "trousers", ["casual"]),
            piece(7, "dress", "knit dress", ["casual"], 4), piece(8, "dress", "t-shirt dress", ["casual"], 2),
            piece(9, "shoes", "boots", ["casual"], 4, waterproof=True), piece(10, "shoes", "sneakers", ["casual"]),
            piece(11, "outerwear", "wool coat", ["casual"], 5), piece(12, "outerwear", "blazer", ["casual"]),
            piece(13, "legwear", "wool tights", ["casual"], 5), piece(14, "accessory", "scarf", ["casual"])]


def ids(items):
    return {i["id"].split("-")[1] for i in items}


def test_around_keeps_only_what_goes_with_the_piece():
    by_id = {i["id"]: i for i in ANCHOR_W}
    pick = lambda n: by_id[f"uuid-{n}"]  # noqa: E731
    pool = outfits.around(ANCHOR_W, pick(1))  # sweater: no other tops, no dresses
    assert pool[0]["id"] == "uuid-1" and ids(pool) == {"1", "4", "5", "6", "9", "10", "11", "12", "13", "14"}
    pool = outfits.around(ANCHOR_W, pick(8))  # t-shirt dress: no bottoms, no other dress, a blouse may go under
    assert ids(pool) == {"8", "2", "3", "9", "10", "11", "12", "13", "14"}  # thin turtleneck + shirt = blouses
    pool = outfits.around(ANCHOR_W, pick(13))  # tights: only skirts and dresses below
    assert {"4", "6"}.isdisjoint(ids(pool)) and {"5", "7", "8"} <= ids(pool)
    pool = outfits.around(ANCHOR_W, pick(9))  # boots: no other shoes
    assert "10" not in ids(pool)
    pool = outfits.around(ANCHOR_W + [{**pick(10), "id": "uuid-99", "_pack_only": True}], {**pick(9), "_pack_only": True})
    assert "_pack_only" not in pool[0] and "99" in ids(pool)  # sport pieces to pack stay


def test_every_outfit_must_have_the_piece_and_may_reuse_it():
    w = ANCHOR_W + [piece(20 + n, "bottom", "jeans", ["casual"]) for n in range(6)]
    pool = outfits.around(w, ANCHOR_W[0])  # the sweater
    compact, by_ref = outfits.build_refs(pool)
    ref = next(r for r, it in by_ref.items() if it["id"] == "uuid-1")
    jeans = [r for r, it in by_ref.items() if it["subcategory"] == "jeans"]
    boots = next(r for r, it in by_ref.items() if it["subcategory"] == "boots")
    coat = next(r for r, it in by_ref.items() if it["subcategory"] == "wool coat")
    raw = {"outfits": [{"name": "A", "items": [ref, jeans[0], boots, coat]},
                       {"name": "B", "items": [ref, jeans[1], boots, coat]}]}
    cold = wx(2, 6, -1)
    valid, errors, _ = outfits.check_outfits(raw, by_ref, cold, anchor="uuid-1")
    assert [v["name"] for v in valid] == ["A", "B"] and errors == []  # the sweater in both is not a repeat
    scarf = next(r for r, it in by_ref.items() if it["subcategory"] == "scarf")
    valid, errors, _ = outfits.check_outfits(raw, by_ref, cold, anchor=by_ref[scarf]["id"])
    assert valid == [] and "must include" in errors[0] and "scarf" in errors[0]
    p = outfits.build_outfit_prompt(compact, {"label": "X", "hours": []}, [], anchor_ref=ref)
    assert f"EVERY outfit must contain {ref}" in p


def test_dress_anchor_outfits_differ_by_the_other_pieces():
    dress = ANCHOR_W[7]  # t-shirt dress
    a = [dress, ANCHOR_W[8]]
    b = [dress, ANCHOR_W[9]]
    assert outfits.outfit_key(a) == outfits.outfit_key(b)  # normally the same outfit
    assert outfits.outfit_key(a, dress["id"]) != outfits.outfit_key(b, dress["id"])
    coat = ANCHOR_W[10]
    out = outfits.fill_up([{"items": a + [coat]}], [{"items": a + [coat]}, {"items": b + [coat]}], 3, dress["id"])
    assert len(out) == 2  # the same coat doesn't make it the same outfit


def test_weather_rules_the_chosen_piece_alone_breaks_are_forgiven():
    hot = wx(24, 33, 24)
    sweater, jeans, sneakers = ANCHOR_W[0], ANCHOR_W[3], ANCHOR_W[9]
    look = [sweater, jeans, sneakers]
    assert any("sweater" in p for p in outfits.weather_problems(look, hot, ANCHOR_W))
    assert not any("sweater" in p for p in outfits.weather_problems(look, hot, ANCHOR_W, anchor=sweater["id"]))
    blazer = ANCHOR_W[11]
    cold = wx(2, 6, -1)
    look = [sweater, jeans, ANCHOR_W[8], blazer]
    assert any("coat" in p for p in outfits.weather_problems(look, cold, ANCHOR_W))
    assert not any("coat" in p for p in outfits.weather_problems(look, cold, ANCHOR_W, anchor=blazer["id"]))
    tights = ANCHOR_W[12]
    o = {"items": [sweater, jeans, ANCHOR_W[8], tights]}
    outfits.fix_legwear(o, cold, ANCHOR_W, anchor=tights["id"])
    assert tights in o["items"]  # never dropped by the repair


def test_weather_service_errors_are_retried_and_explained(monkeypatch):
    import httpx
    answers = []

    def fake_get(url, params=None, timeout=None):
        status, body = answers.pop(0)
        return httpx.Response(status, json=body, request=httpx.Request("GET", url))

    monkeypatch.setattr(weather.httpx, "get", fake_get)
    monkeypatch.setattr(weather.time, "sleep", lambda s: None)
    answers[:] = [(429, {"reason": "Daily API request limit exceeded"}), (200, {"ok": 1})]
    assert weather._get("https://x", {}) == {"ok": 1}  # retried once
    answers[:] = [(429, {"reason": "Daily API request limit exceeded"})] * 2
    try:
        weather._get("https://x", {})
        raise AssertionError("expected WeatherError")
    except weather.WeatherError as e:
        assert "429" in str(e) and "limit exceeded" in str(e)
    answers[:] = [(400, {"reason": "Parameter 'start_date' is out of range"})]  # not retried
    try:
        weather._get("https://x", {})
        raise AssertionError("expected WeatherError")
    except weather.WeatherError as e:
        assert "start_date" in str(e) and answers == []


def test_geocode_asks_in_romanian_and_skips_neighbourhoods(monkeypatch):
    asked = []

    def fake_get(url, params, timeout=15):
        asked.append(params)
        return {"results": [
            {"name": "Bucureştii Noi", "country": "România", "feature_code": "PPLX", "latitude": 1, "longitude": 2},
            {"name": "București", "country": "România", "feature_code": "PPLC", "latitude": 44.43, "longitude": 26.1},
        ]}

    monkeypatch.setattr(weather, "_get", fake_get)
    assert weather.geocode("Bucuresti") == {"lat": 44.43, "lon": 26.1, "label": "București, România"}
    assert asked[0]["language"] == "ro"
