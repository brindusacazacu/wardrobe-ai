"""API tests with Supabase / AI / weather mocked out."""

import os

os.environ.update({"APP_PASSWORD": "pw", "SECRET_KEY": "test", "REMBG_ENABLED": "false"})

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app import ai, db, main, weather  # noqa: E402
from app.config import get_settings  # noqa: E402

get_settings.cache_clear()

ITEMS = [
    {"id": "a", "category": "top", "subcategory": "sweater", "color": "grey", "pattern": "solid", "warmth_level": 4,
     "styles": ["casual"], "waterproof": False, "is_clean": True, "wears_since_wash": 0, "wash_after": 2,
     "image_path": "items/a/photo.jpg", "cutout_path": "items/a/cutout.png"},
    {"id": "b", "category": "bottom", "subcategory": "jeans", "color": "blue", "pattern": "solid", "warmth_level": 3,
     "styles": ["casual"], "waterproof": False, "is_clean": True, "wears_since_wash": 1, "wash_after": 2,
     "image_path": "items/b/photo.jpg", "cutout_path": None},
    {"id": "c", "category": "shoes", "subcategory": "boots", "color": "black", "pattern": "solid", "warmth_level": 4,
     "styles": ["casual"], "waterproof": True, "is_clean": True, "wears_since_wash": 0, "wash_after": 10,
     "image_path": "items/c/photo.jpg", "cutout_path": None},
]
WX = {"lat": 44.4, "lon": 26.1, "label": "Bucharest", "date": "2026-12-02",
      "hours": [{"hour": h, "temp": 4.0, "feels": 1.0, "precip_prob": 60, "precip": 0.5, "wind": 10, "code": 61, "desc": "light rain"}
                for h in range(6, 24)],
      "summary": {"temp_min": 4, "temp_max": 4, "feels_min": 1, "feels_max": 1, "precip_prob_max": 60,
                  "rain_hours": [], "wind_max": 10, "conditions": "light rain"}}


@pytest.fixture
def client(monkeypatch):
    updates, outfits_store = {}, {}
    monkeypatch.setattr(db, "list_items", lambda category=None, clean=None: [dict(i) for i in ITEMS])
    monkeypatch.setattr(db, "signed_urls", lambda paths: {p: f"https://img/{p}" for p in paths if p})
    monkeypatch.setattr(db, "recent_worn_item_ids", lambda days: {"a"})
    monkeypatch.setattr(db, "recent_suggestions", lambda days: [["a", "b", "c"]])
    monkeypatch.setattr(db, "get_items", lambda ids: [dict(i) for i in ITEMS if i["id"] in ids])

    def insert_outfit(data):
        oid = f"o{len(outfits_store) + 1}"
        outfits_store[oid] = {"id": oid, "worn": False, **data}
        return outfits_store[oid]

    monkeypatch.setattr(db, "insert_outfit", insert_outfit)
    monkeypatch.setattr(db, "get_outfit", lambda oid: outfits_store.get(oid))
    monkeypatch.setattr(db, "update_outfit", lambda oid, d: outfits_store[oid].update(d))
    monkeypatch.setattr(db, "update_item", lambda iid, d: updates.setdefault(iid, d))
    monkeypatch.setattr(db, "worn_item_ids_on", lambda day, exclude: {
        i for o in outfits_store.values() if o["worn"] and o["id"] != exclude and str(o.get("date")) == day
        for i in o["item_ids"]})
    monkeypatch.setattr(weather, "get_today", lambda lat=None, lon=None, city=None: WX)
    c = TestClient(main.app)
    c.updates, c.outfits = updates, outfits_store
    return c


def login(c):
    r = c.post("/api/login", json={"password": "pw"})
    assert r.status_code == 200


def test_auth_required(client):
    assert client.get("/api/items").status_code == 401
    r = client.get("/", follow_redirects=False)
    assert r.status_code in (302, 307) and r.headers["location"] == "/login"
    assert client.get("/login").status_code == 200
    assert client.get("/static/css/app.css").status_code == 200
    assert client.post("/api/login", json={"password": "nope"}).status_code == 401


def test_list_items_has_urls(client):
    login(client)
    items = client.get("/api/items").json()
    assert items[0]["cutout_url"] == "https://img/items/a/cutout.png"
    assert items[1]["cutout_url"] == "https://img/items/b/photo.jpg"  # falls back to photo


def test_generate_with_retry(client, monkeypatch):
    login(client)
    calls = []

    def fake_chat(prompt, history=None):
        calls.append(history)
        if history is None:
            assert "|recent" in prompt and "office" in prompt and "uuid" not in prompt
            raw = {"outfits": [{"name": "Bad", "items": ["i1", "i2"], "explanation": "no shoes"}]}
        else:
            assert "shoes" in history[-1]["content"]
            raw = {"outfits": [{"name": "Rainy day", "items": ["i3", "i2", "i1"], "explanation": "boots for rain"}]}
        return raw, [{"role": "user", "content": prompt}]

    monkeypatch.setattr(ai, "outfit_chat", fake_chat)
    r = client.post("/api/outfits/generate", json={"lat": 44.4, "lon": 26.1,
                                                   "slots": [{"time": "09:00-17:00", "activity": "office"}]})
    assert r.status_code == 200, r.text
    data = r.json()
    assert len(calls) == 2
    o = data["outfits"][0]
    assert o["name"] == "Rainy day"
    assert data["dress_code"] == "office" and "winter coat" in data["tip"]
    assert [i["category"] for i in o["items"]] == ["top", "bottom", "shoes"]  # sorted
    assert client.outfits[o["id"]]["item_ids"] == ["a", "b", "c"]


def test_wear_updates_laundry(client, monkeypatch):
    login(client)
    monkeypatch.setattr(ai, "outfit_chat", lambda p, history=None: (
        {"outfits": [{"name": "X", "items": ["i1", "i2", "i3"], "explanation": ""}]}, []))
    oid = client.post("/api/outfits/generate", json={"city": "Bucharest"}).json()["outfits"][0]["id"]
    r = client.post(f"/api/outfits/{oid}/wear").json()
    assert r["now_in_laundry"] == ["jeans"]  # jeans had 1 wear, wash_after 2
    assert client.updates["a"] == {"wears_since_wash": 1, "is_clean": True}
    assert client.outfits[oid]["worn"] is True
    assert client.post(f"/api/outfits/{oid}/wear").json()["already"] is True


def test_generate_needs_shoes(client, monkeypatch):
    login(client)
    monkeypatch.setattr(db, "list_items", lambda category=None, clean=None: [dict(i) for i in ITEMS[:2]])
    r = client.post("/api/outfits/generate", json={"city": "X"})
    assert r.status_code == 400 and "shoes" in r.json()["detail"]


def test_replace_photo_keeps_tags(client, monkeypatch):
    login(client)
    from io import BytesIO
    from PIL import Image
    buf = BytesIO()
    Image.new("RGB", (60, 80), "blue").save(buf, "JPEG")
    uploaded, removed = [], []
    monkeypatch.setattr(db, "get_item", lambda iid: dict(ITEMS[0]))
    monkeypatch.setattr(db, "upload", lambda path, data, ct: uploaded.append(path) or path)
    monkeypatch.setattr(db, "remove_files", lambda paths: removed.extend(paths))
    monkeypatch.setattr(db, "update_item", lambda iid, d: {**ITEMS[0], **d})
    r = client.post("/api/items/a/photo", files={"file": ("p.jpg", buf.getvalue(), "image/jpeg")})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["image_path"] == uploaded[0] and body["image_path"] != ITEMS[0]["image_path"]
    assert body["subcategory"] == "sweater"  # tags untouched
    assert removed == ["items/a/photo.jpg", "items/a/cutout.png"]


def test_item_update_accepts_never(client, monkeypatch):
    login(client)
    seen = {}
    monkeypatch.setattr(db, "update_item", lambda iid, d: seen.update(d) or {**ITEMS[0], **d})
    assert client.patch("/api/items/a", json={"wash_after": 0}).status_code == 200
    assert seen["wash_after"] == 0
    assert client.patch("/api/items/a", json={"wash_after": -1}).status_code == 422


# ---------- trips ----------

def _trip_wx(days=2):
    from datetime import date, timedelta
    start = date.today()
    return {"lat": 45.6, "lon": 25.6, "label": "Brasov, Romania", "days": [
        {"date": (start + timedelta(days=k)).isoformat(), "estimate": k > 0,
         "summary": {"temp_min": 4, "temp_max": 8, "feels_min": 2, "feels_max": 6, "precip_prob_max": 0,
                     "rain_hours": [], "wind_max": 5, "conditions": "overcast"}}
        for k in range(days)]}


def test_trip_plan_packing_and_retry(client, monkeypatch):
    from datetime import date
    login(client)
    monkeypatch.setattr(weather, "get_trip", lambda lat, lon, city, start, n: _trip_wx(n))
    calls = []

    def fake_chat(prompt, history=None, max_tokens=1200):
        calls.append(max_tokens)
        if history is None:
            assert "2-day trip to Brasov" in prompt and "wears_left=1" in prompt and "family" in prompt
            # day 2 is missing shoes -> retry
            raw = {"days": [{"day": 1, "outfits": [{"name": "A", "items": ["i1", "i2", "i3"]}]},
                            {"day": 2, "outfits": [{"name": "B", "items": ["i1", "i2"]}]}]}
        else:
            raw = {"days": [{"day": 1, "outfits": [{"name": "A", "items": ["i1", "i2", "i3"]}]},
                            {"day": 2, "outfits": [{"name": "B", "items": ["i3", "i1", "i2"]}]}]}
        return raw, [{"role": "user", "content": prompt}]

    monkeypatch.setattr(ai, "outfit_chat", fake_chat)
    r = client.post("/api/trips/generate", json={"city": "Brasov", "start": date.today().isoformat(), "days": 2,
                                                 "note": "visiting family"})
    assert r.status_code == 200, r.text
    data = r.json()
    assert len(calls) == 2
    assert [len(d["outfits"]) for d in data["days"]] == [1, 1]
    assert data["days"][1]["estimate"] is True
    assert [i["id"] for i in data["packing"]] == ["a", "b", "c"]
    # jeans have 1 wear left but are planned for 2 days
    assert any("jeans" in w for w in data["warnings"])
    saved = client.outfits[data["days"][1]["outfits"][0]["id"]]
    assert saved["date"] == data["days"][1]["date"] and "day 2/2" in saved["itinerary"]


def test_trip_rejects_past_start(client):
    login(client)
    r = client.post("/api/trips/generate", json={"city": "X", "start": "2020-01-01", "days": 2})
    assert r.status_code == 400


def test_wear_same_day_counts_shared_piece_once(client, monkeypatch):
    login(client)
    monkeypatch.setattr(ai, "outfit_chat", lambda p, history=None: (
        {"outfits": [{"name": "X", "items": ["i1", "i2", "i3"], "explanation": ""}]}, []))
    first = client.post("/api/outfits/generate", json={"city": "Bucharest"}).json()["outfits"][0]["id"]
    second = client.post("/api/outfits/generate", json={"city": "Bucharest"}).json()["outfits"][0]["id"]
    client.post(f"/api/outfits/{first}/wear")
    client.updates.clear()
    client.post(f"/api/outfits/{second}/wear")
    assert client.updates == {}  # all three pieces were already counted today


UP = "items/0b6f1f3e-9a1c-4a51-8f62-3c2a3f5e9d10"


def test_discard_deletes_unsaved_upload(client, monkeypatch):
    removed = []
    monkeypatch.setattr(db, "item_file_paths", lambda: {"items/a/photo.jpg"})
    monkeypatch.setattr(db, "remove_files", lambda paths: removed.extend(paths))
    login(client)
    r = client.post("/api/items/discard", json={"image_path": f"{UP}/photo.jpg", "cutout_path": f"{UP}/cutout.png"})
    assert r.status_code == 200 and removed == [f"{UP}/photo.jpg", f"{UP}/cutout.png"]


def test_discard_refuses_saved_or_foreign_paths(client, monkeypatch):
    removed = []
    monkeypatch.setattr(db, "item_file_paths", lambda: {f"{UP}/photo.jpg"})
    monkeypatch.setattr(db, "remove_files", lambda paths: removed.extend(paths))
    login(client)
    assert client.post("/api/items/discard", json={"image_path": f"{UP}/photo.jpg"}).status_code == 409
    assert client.post("/api/items/discard", json={"image_path": "outfits/x/tryon.jpg"}).status_code == 400
    assert client.post("/api/items/discard", json={"image_path": f"{UP}/../../x.jpg"}).status_code == 400
    assert removed == []


def test_sweep_removes_only_old_unreferenced_folders(monkeypatch):
    old, new = "2026-12-01T10:00:00.000Z", "2099-01-01T10:00:00.000Z"
    tree = {
        "items": [{"name": "saved", "id": None}, {"name": "orphan", "id": None},
                  {"name": "fresh", "id": None}, {"name": ".emptyFolderPlaceholder", "id": "f"}],
        "items/saved": [{"name": "photo.jpg", "id": "1", "created_at": old}],
        "items/orphan": [{"name": "photo.jpg", "id": "2", "created_at": old},
                         {"name": "cutout.png", "id": "3", "created_at": old}],
        "items/fresh": [{"name": "photo.jpg", "id": "4", "created_at": new}],
    }
    removed = []
    monkeypatch.setattr(db, "item_file_paths", lambda: {"items/saved/photo.jpg"})
    monkeypatch.setattr(db, "list_folder", lambda path: tree.get(path, []))
    monkeypatch.setattr(db, "remove_files", lambda paths: removed.extend(paths))
    assert main.sweep_orphan_photos() == 1
    assert removed == ["items/orphan/photo.jpg", "items/orphan/cutout.png"]


def test_generate_for_another_day(client, monkeypatch):
    from datetime import date, timedelta
    login(client)
    day = date.today() + timedelta(days=3)
    asked = []
    monkeypatch.setattr(weather, "get_day", lambda lat=None, lon=None, city=None, day=None: (
        asked.append(day) or {**WX, "date": day.isoformat()}))
    prompts = []
    monkeypatch.setattr(ai, "outfit_chat", lambda p, history=None: (prompts.append(p) or (
        {"outfits": [{"name": "X", "items": ["i1", "i2", "i3"], "explanation": ""}]}, [])))
    r = client.post("/api/outfits/generate", json={"city": "Bucharest", "day": day.isoformat()})
    assert r.status_code == 200, r.text
    assert asked == [day] and f"outfits for {day.isoformat()}" in prompts[0]
    oid = r.json()["outfits"][0]["id"]
    assert client.outfits[oid]["date"] == day.isoformat()  # saved for that day

    w = client.get(f"/api/weather?city=Bucharest&day={day.isoformat()}")
    assert w.status_code == 200 and w.json()["date"] == day.isoformat()
    too_far = (date.today() + timedelta(days=20)).isoformat()
    r = client.post("/api/outfits/generate", json={"city": "Bucharest", "day": too_far})
    assert r.status_code == 400 and "days ahead" in r.json()["detail"]
    past = (date.today() - timedelta(days=5)).isoformat()
    assert client.get(f"/api/weather?city=X&day={past}").status_code == 400


def test_generate_around_a_chosen_item(client, monkeypatch):
    login(client)
    dress = {**ITEMS[0], "id": "d", "category": "dress", "subcategory": "knit dress", "warmth_level": 4}
    tights = {**ITEMS[0], "id": "t", "category": "legwear", "subcategory": "wool tights", "warmth_level": 5}
    wardrobe = ITEMS + [dress, tights]
    monkeypatch.setattr(db, "list_items", lambda category=None, clean=None: [dict(i) for i in wardrobe])
    monkeypatch.setattr(db, "get_item", lambda iid: next((dict(i) for i in wardrobe if i["id"] == iid), None))
    prompts = []

    def fake_chat(prompt, history=None):
        prompts.append(prompt)
        lines = [ln.split("|") for ln in prompt.split("\n") if ln[:1] == "i" and "|" in ln]
        ref = {cat: r for r, cat, *_ in lines}
        assert "top" not in ref and "bottom" not in ref  # only what goes with a dress
        return {"outfits": [
            {"name": "One", "items": [ref["dress"], ref["shoes"], ref["legwear"]], "explanation": ""},
            {"name": "Two", "items": [ref["dress"], ref["shoes"]], "explanation": ""},
        ]}, []

    monkeypatch.setattr(ai, "outfit_chat", fake_chat)
    r = client.post("/api/outfits/generate", json={"city": "Bucharest", "anchor_item_id": "d"})
    assert r.status_code == 200, r.text
    data = r.json()
    assert "MUST INCLUDE" in prompts[0] and data["anchor_item_id"] == "d"
    assert all("d" in [i["id"] for i in o["items"]] for o in data["outfits"])

    dirty = {**dress, "is_clean": False}
    monkeypatch.setattr(db, "get_item", lambda iid: dirty)
    r = client.post("/api/outfits/generate", json={"city": "Bucharest", "anchor_item_id": "d"})
    assert r.status_code == 400 and "laundry" in r.json()["detail"]
    monkeypatch.setattr(db, "get_item", lambda iid: None)
    assert client.post("/api/outfits/generate", json={"city": "X", "anchor_item_id": "zz"}).status_code == 404
    # tights with nothing to wear them with
    monkeypatch.setattr(db, "list_items", lambda category=None, clean=None: [dict(i) for i in ITEMS + [tights]])
    monkeypatch.setattr(db, "get_item", lambda iid: dict(tights))
    r = client.post("/api/outfits/generate", json={"city": "X", "anchor_item_id": "t"})
    assert r.status_code == 400 and "skirt" in r.json()["detail"]


def test_phone_fetches_the_weather_for_the_server(client, monkeypatch):
    """Open-Meteo rate-limits the server's shared IP: the server says what to fetch, the phone fetches it."""
    from datetime import date, timedelta
    import httpx
    login(client)
    monkeypatch.setattr(httpx, "get", lambda *a, **k: (_ for _ in ()).throw(AssertionError("server fetched")))
    day = (date.today() + timedelta(days=2)).isoformat()
    body = {"city": "București", "day": day, "fetched": []}

    def open_meteo(req):  # what the phone would get
        if "geocoding" in req["url"]:
            return {"results": [{"latitude": 44.43, "longitude": 26.1, "name": "București", "country": "Romania"}]}
        assert req["params"]["start_date"] == day and req["params"]["latitude"] == 44.43
        times = [f"{day}T{h:02d}:00" for h in range(24)]
        return {"hourly": {"time": times, "temperature_2m": [9.0] * 24, "apparent_temperature": [7.0] * 24,
                           "precipitation_probability": [0] * 24, "precipitation": [0.0] * 24,
                           "weather_code": [3] * 24, "wind_speed_10m": [4.0] * 24}}

    rounds = 0
    while True:
        r = client.post("/api/weather", json=body)
        if r.status_code != 428:
            break
        rounds += 1
        body["fetched"] += [{**req, "body": open_meteo(req)} for req in r.json()["fetch"]]
    assert r.status_code == 200, r.text
    assert rounds == 2 and r.json()["label"] == "București, Romania" and r.json()["summary"]["feels_min"] == 7

    # an Open-Meteo error the phone got is explained, not retried forever
    body["fetched"][-1]["body"] = {"error": True, "reason": "Daily API request limit exceeded"}
    r = client.post("/api/weather", json=body)
    assert r.status_code == 502 and "limit exceeded" in r.json()["detail"]

    # generate goes through the same exchange before any AI call
    monkeypatch.setattr(ai, "outfit_chat", lambda *a, **k: (_ for _ in ()).throw(AssertionError("AI called")))
    r = client.post("/api/outfits/generate", json={"lat": 1.5, "lon": 2.5, "day": day, "fetched": []})
    assert r.status_code == 428 and r.json()["fetch"][0]["params"]["latitude"] == 1.5


def test_edit_outfit(client, monkeypatch):
    login(client)
    skirt = {**ITEMS[1], "id": "s", "subcategory": "skirt", "color": "black"}
    tee = {**ITEMS[0], "id": "t", "subcategory": "t-shirt", "is_clean": False}
    wardrobe = ITEMS + [skirt, tee]
    monkeypatch.setattr(db, "get_items", lambda ids: [dict(i) for i in wardrobe if i["id"] in ids])
    monkeypatch.setattr(ai, "outfit_chat", lambda p, history=None: (
        {"outfits": [{"name": "X", "items": ["i1", "i2", "i3"], "explanation": "why"}]}, []))
    oid = client.post("/api/outfits/generate", json={"city": "B"}).json()["outfits"][0]["id"]

    r = client.patch(f"/api/outfits/{oid}", json={"item_ids": ["c", "s", "a"]})  # jeans -> skirt
    assert r.status_code == 200, r.text
    assert [i["id"] for i in r.json()["items"]] == ["a", "s", "c"] and r.json()["edited"] is True
    assert client.outfits[oid]["item_ids"] == ["a", "s", "c"] and client.outfits[oid]["explanation"] == "Edited by you."

    bad = client.patch(f"/api/outfits/{oid}", json={"item_ids": ["a", "s"]})
    assert bad.status_code == 400 and "shoes" in bad.json()["detail"]
    assert "laundry" in client.patch(f"/api/outfits/{oid}", json={"item_ids": ["t", "s", "c"]}).json()["detail"]
    assert client.patch(f"/api/outfits/{oid}", json={"item_ids": ["a", "zz", "c"]}).status_code == 400
    assert client.patch("/api/outfits/nope", json={"item_ids": ["a"]}).status_code == 404

    client.post(f"/api/outfits/{oid}/wear")
    r = client.patch(f"/api/outfits/{oid}", json={"item_ids": ["a", "b", "c"]})
    assert r.status_code == 400 and "already worn" in r.json()["detail"]
