from __future__ import annotations

import hmac
from contextlib import nullcontext
import logging
import re
import threading
import time
import uuid
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from fastapi import FastAPI, File, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from itsdangerous import BadSignature, TimestampSigner
from postgrest.exceptions import APIError

from . import ai, db, images, laundry, occasion, outfits, weather
from .config import get_settings
from .models import (GarmentTags, GenerateRequest, ItemCreate, ItemUpdate, LoginRequest, OutfitEdit, TripRequest,
                     UploadDiscard, WeatherRequest, default_wash_after)

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("dulap")

ROOT = Path(__file__).resolve().parent.parent
STATIC = ROOT / "static"
COOKIE = "dulap_session"
MAX_UPLOAD = 20 * 1024 * 1024

app = FastAPI(title="Dulap", docs_url=None, redoc_url=None)
app.mount("/static", StaticFiles(directory=STATIC), name="static")


# ---------------- auth ----------------

def _signer() -> TimestampSigner:
    return TimestampSigner(get_settings().secret_key, salt="dulap-login")


def _is_authed(request: Request) -> bool:
    token = request.cookies.get(COOKIE)
    if not token:
        return False
    try:
        _signer().unsign(token, max_age=get_settings().session_days * 86400)
        return True
    except BadSignature:
        return False


PUBLIC_PATHS = {"/login", "/api/login", "/api/health", "/manifest.webmanifest", "/sw.js", "/favicon.ico"}


@app.middleware("http")
async def auth_middleware(request: Request, call_next):
    path = request.url.path
    if path in PUBLIC_PATHS or path.startswith("/static/") or _is_authed(request):
        response = await call_next(request)
        if path.startswith("/static/"):
            # always revalidate (cheap 304 via ETag) so phones pick up new JS/CSS right after a deploy
            response.headers.setdefault("Cache-Control", "no-cache")
        return response
    if path.startswith("/api/"):
        return JSONResponse({"detail": "Not logged in"}, status_code=401)
    return RedirectResponse("/login")


@app.post("/api/login")
def login(body: LoginRequest, request: Request):
    if not hmac.compare_digest(body.password.encode(), get_settings().app_password.encode()):
        time.sleep(1)  # slow down guessing
        raise HTTPException(401, "Wrong password")
    secure = request.url.scheme == "https" or request.headers.get("x-forwarded-proto") == "https"
    resp = JSONResponse({"ok": True})
    resp.set_cookie(
        COOKIE,
        _signer().sign("ok").decode(),
        max_age=get_settings().session_days * 86400,
        httponly=True,
        secure=secure,
        samesite="none" if secure else "lax",  # "none" so it also works inside the HF Spaces iframe
    )
    return resp


@app.post("/api/logout")
def logout():
    resp = JSONResponse({"ok": True})
    resp.delete_cookie(COOKIE)
    return resp


# ---------------- errors ----------------

@app.exception_handler(db.DBError)
def _db_error(_, exc):
    return JSONResponse({"detail": str(exc)}, status_code=503)


@app.exception_handler(APIError)
def _supabase_error(_, exc):
    log.error("Supabase error: %s", exc)
    msg = getattr(exc, "message", None) or str(exc)
    if "permission denied" in msg:
        msg += " – run the GRANT line from supabase/schema.sql in the Supabase SQL Editor, and use the sb_secret_ key."
    return JSONResponse({"detail": f"Database error: {msg}"}, status_code=503)


@app.exception_handler(weather.NeedFetch)
def _need_fetch(_, exc):
    # not an error: the phone makes this weather request and repeats the call with the answer
    return JSONResponse({"detail": "The weather has to be fetched by the phone first.", "fetch": [exc.request]},
                        status_code=428)


def _weather_source(fetched) -> object:
    """Weather fetched by the phone when it sent some (even none yet), else by the server."""
    return weather.from_phone([f.model_dump() for f in fetched]) if fetched is not None else nullcontext()


@app.exception_handler(ai.AIError)
def _ai_error(_, exc):
    return JSONResponse({"detail": str(exc)}, status_code=502)


# ---------------- pages ----------------

def _page(name: str):
    return FileResponse(STATIC / name, headers={"Cache-Control": "no-cache"})


@app.get("/")
def page_today():
    return _page("index.html")


@app.get("/trip")
def page_trip():
    return _page("trip.html")


@app.get("/wardrobe")
def page_wardrobe():
    return _page("wardrobe.html")


@app.get("/add")
def page_add():
    return _page("add.html")


@app.get("/login")
def page_login():
    return _page("login.html")


@app.get("/manifest.webmanifest")
def manifest():
    return FileResponse(STATIC / "manifest.webmanifest", media_type="application/manifest+json")


@app.get("/sw.js")
def service_worker():
    return FileResponse(STATIC / "js" / "sw.js", media_type="application/javascript",
                        headers={"Cache-Control": "no-cache"})


@app.get("/favicon.ico")
def favicon():
    return FileResponse(STATIC / "icons" / "icon-192.png", media_type="image/png")


@app.get("/api/health")
def health():
    s = get_settings()
    return {
        "ok": True,
        "supabase": bool(s.supabase_url and s.supabase_key),
        "llm": bool(s.llm_api_key),
        "llm_model": s.llm_text_model,
        "rembg": s.rembg_enabled,
        "memory_mb": _memory_mb(),
    }


def _memory_mb() -> dict | None:
    """Current and peak memory of this process (Linux only), to watch the 512 MB limit."""
    try:
        status = Path("/proc/self/status").read_text()
    except OSError:
        return None
    vals = dict(line.split(":", 1) for line in status.splitlines() if line.startswith(("VmRSS", "VmHWM")))
    return {k: round(int(v.split()[0]) / 1024) for k, v in vals.items()}


# ---------------- wardrobe ----------------

def _read_image(file: UploadFile):
    data = file.file.read(MAX_UPLOAD + 1)
    if len(data) > MAX_UPLOAD:
        raise HTTPException(413, "Photo too large (max 20 MB)")
    try:
        return images.load_image(data)
    except Exception:
        raise HTTPException(400, "Could not read this image format")


def _store_photo(img) -> tuple[str, str | None]:
    """Upload the photo + background-free cut-out under a fresh folder; returns their paths."""
    base = f"items/{uuid.uuid4()}"
    image_path = db.upload(f"{base}/photo.jpg", images.to_jpeg(img, max_side=1280), "image/jpeg")
    cut = images.cutout(img)
    cutout_path = db.upload(f"{base}/cutout.png", images.to_png(cut), "image/png") if cut else None
    return image_path, cutout_path


# ---- clean-up of photos that never became an item ----

UPLOAD_PATH = re.compile(r"items/[0-9a-f-]{36}/(photo\.jpg|cutout\.png)")
ORPHAN_AGE = timedelta(hours=24)  # an analysed photo may wait this long for its "Save"
SWEEP_EVERY = 12 * 3600
_sweep = {"last": 0.0}
_sweep_lock = threading.Lock()


def _stamp(value: str | None) -> datetime | None:
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")) if value else None
    except ValueError:
        return None


def sweep_orphan_photos() -> int:
    """Delete upload folders that no item points at and that are older than ORPHAN_AGE.
    Catches photos left behind when the Add page was closed without Save or Discard."""
    used = {p.rsplit("/", 1)[0] for p in db.item_file_paths()}
    cutoff = datetime.now(timezone.utc) - ORPHAN_AGE
    removed = 0
    for entry in db.list_folder("items"):
        folder = f"items/{entry['name']}"
        if entry.get("id") is not None or folder in used:  # a loose file, or a saved item's folder
            continue
        files = db.list_folder(folder)
        stamps = [_stamp(f.get("created_at")) for f in files]
        if not files or any(t is None or t > cutoff for t in stamps):
            continue
        db.remove_files([f"{folder}/{f['name']}" for f in files])
        removed += 1
    return removed


def _maybe_sweep() -> None:
    """Run the sweep in the background, at most every SWEEP_EVERY seconds."""
    with _sweep_lock:
        if time.time() - _sweep["last"] < SWEEP_EVERY:
            return
        _sweep["last"] = time.time()

    def run():
        try:
            n = sweep_orphan_photos()
            if n:
                log.info("Removed %d unsaved photo upload(s)", n)
        except Exception:
            log.warning("Orphan photo sweep failed", exc_info=True)

    threading.Thread(target=run, daemon=True).start()


@app.post("/api/items/discard")
def discard_upload(body: UploadDiscard):
    """Delete the photos of an analysed garment the user chose not to save."""
    paths = [p for p in (body.image_path, body.cutout_path) if p]
    if not all(UPLOAD_PATH.fullmatch(p) for p in paths):
        raise HTTPException(400, "Not an uploaded photo")
    if set(paths) & db.item_file_paths():
        raise HTTPException(409, "This photo belongs to a saved item")
    db.remove_files(paths)
    return {"ok": True}


@app.post("/api/items/analyze")
def analyze_item(file: UploadFile = File(...)):
    _maybe_sweep()
    img = _read_image(file)
    warning = None
    try:
        tags = ai.tag_garment(images.to_jpeg(img, max_side=ai.TAG_IMAGE_SIDE)).model_dump()
    except ai.AIError as e:
        warning = f"AI tagging failed, please fill in the details yourself. ({e})"
        tags = GarmentTags().model_dump()  # defaults – user fills them in
    tags["wash_after"] = default_wash_after(tags["category"])

    image_path, cutout_path = _store_photo(img)
    urls = db.signed_urls([image_path, cutout_path])
    return {
        "tags": tags,
        "image_path": image_path,
        "cutout_path": cutout_path,
        "image_url": urls.get(image_path),
        "cutout_url": urls.get(cutout_path) or urls.get(image_path),
        "warning": warning,
    }


@app.post("/api/items")
def create_item(body: ItemCreate):
    item = db.insert_item(body.model_dump())
    return db.with_urls([item])[0]


@app.get("/api/items")
def list_items(category: str | None = None, clean: bool | None = None):
    return db.with_urls(db.list_items(category, clean))


@app.patch("/api/items/{item_id}")
def update_item(item_id: str, body: ItemUpdate):
    data = body.model_dump(exclude_none=True)
    if data.get("is_clean") is True:
        data["wears_since_wash"] = 0
    item = db.update_item(item_id, data)
    if not item:
        raise HTTPException(404, "Item not found")
    return db.with_urls([item])[0]


@app.delete("/api/items/{item_id}")
def delete_item(item_id: str):
    item = db.get_item(item_id)
    if not item:
        raise HTTPException(404, "Item not found")
    db.delete_item(item_id)
    try:
        db.remove_files([item.get("image_path"), item.get("cutout_path")])
    except Exception:
        log.warning("Could not delete files for %s", item_id)
    return {"ok": True}


@app.post("/api/items/{item_id}/photo")
def replace_photo(item_id: str, file: UploadFile = File(...)):
    """Swap an item's photo (and cut-out) but keep all its tags."""
    item = db.get_item(item_id)
    if not item:
        raise HTTPException(404, "Item not found")
    img = _read_image(file)
    image_path, cutout_path = _store_photo(img)
    updated = db.update_item(item_id, {"image_path": image_path, "cutout_path": cutout_path})
    try:
        db.remove_files([item.get("image_path"), item.get("cutout_path")])
    except Exception:
        log.warning("Could not delete old files for %s", item_id)
    return db.with_urls([updated])[0]


@app.post("/api/items/{item_id}/washed")
def item_washed(item_id: str):
    item = db.update_item(item_id, laundry.apply_wash())
    if not item:
        raise HTTPException(404, "Item not found")
    return db.with_urls([item])[0]


@app.post("/api/laundry/wash-all")
def wash_all():
    return {"washed": db.wash_all()}


# ---------------- weather ----------------

PLAN_AHEAD = weather.FORECAST_DAYS_MAX - 1  # the furthest day the forecast covers


def _day_weather(lat: float | None, lon: float | None, city: str | None, day: date | None, fetched=None) -> dict:
    """Hourly weather for `day` (None = today). Days the forecast doesn't cover are refused."""
    if day is not None:
        # the phone sends its own date: allow a day of time-zone difference with the server
        today = date.today()
        if day < today - timedelta(days=1):
            raise HTTPException(400, "This day is in the past. Pick today or a day ahead.")
        if day > today + timedelta(days=PLAN_AHEAD):
            raise HTTPException(400, f"The forecast only goes {PLAN_AHEAD} days ahead. Pick an earlier day.")
    try:
        with _weather_source(fetched):
            return weather.get_day(lat, lon, city, day)
    except ValueError as e:
        raise HTTPException(400, str(e))
    except weather.WeatherError as e:
        raise HTTPException(502, str(e))


@app.get("/api/weather")
def get_weather(lat: float | None = None, lon: float | None = None, city: str | None = None,
                day: date | None = None):
    return _day_weather(lat, lon, city, day)


@app.post("/api/weather")
def post_weather(body: WeatherRequest):
    return _day_weather(body.lat, body.lon, body.city, body.day, body.fetched)


# ---------------- outfits ----------------

def _enough_items(items: list[dict]) -> str | None:
    cats = {it["category"] for it in items}
    if "shoes" not in cats:
        return "Add at least one clean pair of shoes first."
    if "dress" not in cats and not {"top", "bottom"} <= cats:
        return "Add at least one clean top and one clean bottom (or a dress) first."
    return None


@app.post("/api/outfits/generate")
def generate_outfits(body: GenerateRequest):
    s = get_settings()
    anchor = _anchor_item(body.anchor_item_id)
    wx = _day_weather(body.lat, body.lon, body.city, body.day, body.fetched)

    exclude = set(body.exclude_item_ids)
    items = [it for it in db.list_items(clean=True) if it["id"] not in exclude and not occasion.needs_base(it)]
    if anchor:
        items = [it for it in items if it["id"] != anchor["id"]] + [anchor]
    missing = _enough_items(items)
    if missing:
        raise HTTPException(400, missing)

    recent = db.recent_worn_item_ids(s.avoid_recent_days)
    for it in items:
        it["_recent"] = it["id"] in recent

    slots = []
    for sl in body.slots:
        if not (sl.time or sl.activity):
            continue
        row = {"time": sl.time, "activity": sl.activity}
        sw = weather.slot_weather(wx["hours"], sl.time)
        if sw:
            row["weather"] = sw
        slots.append(row)

    code, sport = occasion.dress_code([sl["activity"] for sl in slots], body.note)
    past = db.recent_suggestions(s.avoid_suggested_days)
    suggested = Counter(i for ids in past for i in ids)
    main_ids = {it["id"] for it in items if it["category"] in outfits.MAIN_CLOTHES}
    # with a chosen piece, the outfits are about that piece: what was suggested lately doesn't matter
    recent_keys = set() if anchor else {frozenset(ids) & main_ids for ids in past}
    summary = wx.get("summary") or {}
    pool = occasion.shortlist(items, code, sport, summary, body.note, suggested)
    if anchor:
        pool = outfits.around(pool, anchor)
        missing = _anchor_partners(pool) or _enough_items(pool)
        if missing:
            raise HTTPException(400, f"Can't build an outfit with the {_item_name(anchor)}: {missing}")
    log.info("Dress code %s: %d of %d items shortlisted", code, len(pool), len(items))

    anchor_id = anchor["id"] if anchor else None
    compact, by_ref = outfits.build_refs(pool)
    anchor_ref = next((r for r, it in by_ref.items() if it["id"] == anchor_id), None)
    when = "today" if body.day is None or body.day <= date.today() else wx["date"]
    prompt = outfits.build_outfit_prompt(compact, wx, slots, body.note, s.outfits_per_request, code,
                                         anchor_ref=anchor_ref, when=when)
    raw, history = ai.outfit_chat(prompt)
    valid, errors, rule_breakers = outfits.check_outfits(raw, by_ref, wx, recent=recent_keys, anchor=anchor_id)

    if len(valid) < s.outfits_per_request and errors:
        log.info("Retrying outfit generation: %s", errors)
        fix = (
            "Some outfits break the rules: " + " | ".join(errors)
            + f". Return the complete corrected JSON with {s.outfits_per_request} valid outfits."
        )
        try:
            raw2, _ = ai.outfit_chat("", history + [{"role": "user", "content": fix}])
            valid2, _, rule_breakers2 = outfits.check_outfits(raw2, by_ref, wx, accepted=valid, recent=recent_keys,
                                                              anchor=anchor_id)
            valid += valid2  # keep the good outfits from both attempts
            rule_breakers += rule_breakers2
        except ai.AIError:
            pass

    valid = outfits.fill_up(valid, rule_breakers, s.outfits_per_request, anchor_id)
    if not valid:
        # wardrobe can't satisfy every rule (e.g. nothing light enough) – show the best effort
        valid = rule_breakers[:1]
    if not valid:
        raise HTTPException(502, "The AI could not build a valid outfit. Please try again.")
    valid = valid[: s.outfits_per_request]

    wx_text = _weather_text(wx.get("summary") or {})
    itinerary = "; ".join(f"{sl['time']} {sl['activity']}".strip() for sl in slots)
    result = []
    for o in valid:
        its = outfits.sort_items(o["items"])
        saved = db.insert_outfit({
            "date": wx.get("date") or date.today().isoformat(),
            "name": o["name"],
            "item_ids": [it["id"] for it in its],
            "explanation": o["explanation"],
            "weather_summary": wx_text,
            "itinerary": itinerary,
        })
        for it in its + o["pack"]:
            it.pop("_recent", None)
            it.pop("_pack_only", None)
        result.append({"id": saved["id"], "name": o["name"], "explanation": o["explanation"],
                       "items": db.with_urls(its), "pack": db.with_urls(o["pack"])})
    tip = _anchor_tip(anchor, summary) if anchor else None
    return {"weather": wx, "outfits": result, "dress_code": code, "tip": tip or _coat_tip(items, summary),
            "anchor_item_id": anchor_id}


def _item_name(item: dict) -> str:
    return " ".join(x for x in (item.get("color"), item.get("subcategory") or item.get("category")) if x)


def _anchor_item(item_id: str | None) -> dict | None:
    """The piece the user wants every outfit built around, if it can be worn today."""
    if not item_id:
        return None
    item = db.get_item(item_id)
    if not item:
        raise HTTPException(404, "This item is no longer in your wardrobe.")
    if not item.get("is_clean", True):
        raise HTTPException(400, f"The {_item_name(item)} is in the laundry. Mark it as washed first.")
    if occasion.needs_base(item):
        raise HTTPException(400, f"The {_item_name(item)} is never suggested on its own, so outfits can't be built around it.")
    return item


def _anchor_partners(pool: list[dict]) -> str | None:
    """Legwear needs a skirt, shorts or a dress to go with."""
    if pool[0]["category"] == "legwear" and not outfits.bare_legs_possible(pool):
        return "it needs a clean skirt, shorts or a dress."
    return None


def _anchor_tip(anchor: dict, summary: dict) -> str | None:
    if not summary or not occasion.wrong_for_weather(anchor, summary):
        return None
    warm = (summary.get("temp_max") or 0) >= 27
    return f"Heads up: the {_item_name(anchor)} is {'warm' if warm else 'light'} for this weather."


def _coat_tip(items: list[dict], summary: dict) -> str | None:
    feels = summary.get("feels_min", summary.get("temp_min"))
    if feels is None or feels >= 8 or occasion.warm_coats(items, feels):
        return None
    return (f"It feels like {round(feels)}° at the coldest and there is no clean winter coat in your wardrobe, so "
            "wear your own on top. Add a photo of it and it will be part of the outfits.")


@app.post("/api/trips/generate")
def generate_trip(body: TripRequest):
    today = date.today()
    if body.start < today - timedelta(days=1):
        raise HTTPException(400, "The trip start date is in the past.")
    if body.start > today + timedelta(days=330):
        raise HTTPException(400, "Pick a start date within the next 11 months.")
    try:
        with _weather_source(body.fetched):
            wx = weather.get_trip(body.lat, body.lon, body.city, body.start, body.days)
    except ValueError as e:
        raise HTTPException(400, str(e))
    except weather.WeatherError as e:
        raise HTTPException(502, str(e))

    items = [it for it in db.list_items(clean=True) if not occasion.needs_base(it)]
    missing = _enough_items(items)
    if missing:
        raise HTTPException(400, missing)

    compact, by_ref = outfits.build_refs(items, with_wears=True)
    prompt = outfits.build_trip_prompt(compact, wx["label"], wx["days"], body.note, body.per_day)
    n = body.days * body.per_day
    max_tokens = min(4096, 400 + 120 * n)
    raw, history = ai.outfit_chat(prompt, max_tokens=max_tokens)
    best = outfits.check_trip(raw, by_ref, wx["days"], body.per_day)

    if best["errors"]:
        log.info("Retrying trip plan: %s", best["errors"])
        fix = ("Some days break the rules: " + " | ".join(best["errors"])
               + f". Return the complete corrected JSON for all {body.days} days.")
        try:
            raw2, _ = ai.outfit_chat("", history + [{"role": "user", "content": fix}], max_tokens=max_tokens)
            second = outfits.check_trip(raw2, by_ref, wx["days"], body.per_day)
            if (second["missing"], len(second["errors"])) < (best["missing"], len(best["errors"])):
                best = second
        except ai.AIError:
            pass

    if best["missing"] == n:
        raise HTTPException(502, "The AI could not plan this trip. Please try again.")

    note = f"Trip to {wx['label']}" + (f": {body.note.strip()}" if body.note.strip() else "")
    days_out = []
    for k, (day, outs) in enumerate(zip(wx["days"], best["days"]), start=1):
        saved_outs = []
        for j, o in enumerate(outs):
            its = outfits.sort_items(o["items"])
            saved = db.insert_outfit({
                "date": day["date"],
                "name": o["name"],
                "item_ids": [it["id"] for it in its],
                "explanation": o["explanation"],
                "weather_summary": _weather_text(day.get("summary") or {}),
                "itinerary": f"{note} · day {k}/{body.days}" + (" · evening" if j == 1 else ""),
            })
            saved_outs.append({"id": saved["id"], "name": o["name"], "explanation": o["explanation"],
                               "evening": j == 1, "items": db.with_urls(its), "pack": db.with_urls(o["pack"])})
        days_out.append({"day": k, "date": day["date"], "estimate": day["estimate"],
                         "summary": day.get("summary") or {}, "outfits": saved_outs})
    packing = db.with_urls(outfits.packing_list(best["days"]))
    return {"label": wx["label"], "days": days_out, "packing": packing, "warnings": best["warnings"]}


def _weather_text(summary: dict) -> str:
    if not summary:
        return ""
    return (f"{summary.get('temp_min')}–{summary.get('temp_max')}°C, {summary.get('conditions', '')}, "
            f"rain up to {summary.get('precip_prob_max')}%")


EDITED = "Edited by you."


@app.patch("/api/outfits/{outfit_id}")
def edit_outfit(outfit_id: str, body: OutfitEdit):
    """Swap, add or remove pieces of a suggested outfit. Only the basics are enforced (top + bottom or a
    dress, one pair of shoes...): the rest is the user's choice."""
    outfit = db.get_outfit(outfit_id)
    if not outfit:
        raise HTTPException(404, "Outfit not found")
    if outfit.get("worn"):
        raise HTTPException(400, "This outfit was already worn, so it can't be changed.")
    ids = list(dict.fromkeys(body.item_ids))
    items = db.get_items(ids)
    by_id = {it["id"]: it for it in items}
    if len(by_id) != len(ids):
        raise HTTPException(400, "Some of these pieces are no longer in your wardrobe.")
    dirty = [_item_name(it) for it in items if not it.get("is_clean", True)]
    if dirty:
        raise HTTPException(400, f"In the laundry: {', '.join(dirty)}. Choose something clean.")
    problems = outfits.validate_outfit(ids, by_id)
    if problems:
        raise HTTPException(400, "The outfit " + "; ".join(problems) + ".")
    its = outfits.sort_items(items)
    db.update_outfit(outfit_id, {"item_ids": [it["id"] for it in its], "explanation": EDITED})
    return {"id": outfit_id, "items": db.with_urls(its), "explanation": EDITED, "edited": True}


@app.post("/api/outfits/{outfit_id}/wear")
def wear_outfit(outfit_id: str):
    outfit = db.get_outfit(outfit_id)
    if not outfit:
        raise HTTPException(404, "Outfit not found")
    if outfit.get("worn"):
        return {"ok": True, "already": True}
    db.update_outfit(outfit_id, {"worn": True})
    # a piece worn by two outfits on the same day (day + evening) counts as one wear
    already = db.worn_item_ids_on(str(outfit.get("date")), outfit_id) if outfit.get("date") else set()
    to_wash = []
    for it in db.get_items([i for i in (outfit.get("item_ids") or []) if i not in already]):
        upd = laundry.apply_wear(it)
        db.update_item(it["id"], upd)
        if not upd["is_clean"]:
            to_wash.append(it.get("subcategory") or it["category"])
    return {"ok": True, "now_in_laundry": to_wash}
