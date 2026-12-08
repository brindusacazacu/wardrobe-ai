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
            assert '"recent": true' in prompt and "office" in prompt and "uuid" not in prompt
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


def test_tryon_falls_back_without_mannequin(client, monkeypatch, tmp_path):
    login(client)
    monkeypatch.setattr(ai, "outfit_chat", lambda p, history=None: (
        {"outfits": [{"name": "X", "items": ["i1", "i2", "i3"], "explanation": ""}]}, []))
    oid = client.post("/api/outfits/generate", json={"city": "X"}).json()["outfits"][0]["id"]

    from io import BytesIO
    from PIL import Image
    buf = BytesIO()
    Image.new("RGB", (50, 80), "red").save(buf, "PNG")
    monkeypatch.setattr(db, "download", lambda p: buf.getvalue())
    monkeypatch.setattr(get_settings(), "mannequin_path", str(tmp_path / "missing.png"))
    r = client.post(f"/api/outfits/{oid}/tryon").json()
    assert r["fallback"] == "collage" and "mannequin" in r["message"].lower()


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


def test_tryon_partial_result_not_cached(client, monkeypatch):
    login(client)
    monkeypatch.setattr(ai, "outfit_chat", lambda p, history=None: (
        {"outfits": [{"name": "X", "items": ["i1", "i2", "i3"], "explanation": ""}]}, []))
    oid = client.post("/api/outfits/generate", json={"city": "X"}).json()["outfits"][0]["id"]
    from io import BytesIO
    from PIL import Image
    buf = BytesIO()
    Image.new("RGB", (50, 80), "red").save(buf, "PNG")
    monkeypatch.setattr(db, "download", lambda p: buf.getvalue())
    monkeypatch.setattr(db, "upload", lambda path, data, ct: path)
    from app import tryon
    seen = []
    monkeypatch.setattr(tryon, "render", lambda steps: seen.append([k for _, k in steps]) or (b"jpg", "Only partly dressed: quota"))
    r = client.post(f"/api/outfits/{oid}/tryon").json()
    assert seen == [["upper_body", "lower_body"]]
    assert r["message"].startswith("Only partly") and r["url"]
    assert not client.outfits[oid].get("tryon_path")  # not cached -> can retry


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
            assert "2-day trip to Brasov" in prompt and '"wears_left": 1' in prompt and "family" in prompt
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
