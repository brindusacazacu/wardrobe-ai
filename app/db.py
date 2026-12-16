"""Supabase access: tables `items`, `outfits` and the private storage bucket."""

from __future__ import annotations

import time
from datetime import date, datetime, timedelta, timezone

from supabase import Client, create_client

from .config import get_settings

_sb: Client | None = None
_url_cache: dict[str, tuple[str, float]] = {}


class DBError(RuntimeError):
    pass


def sb() -> Client:
    global _sb
    if _sb is None:
        s = get_settings()
        if not s.supabase_url or not s.supabase_key:
            raise DBError("SUPABASE_URL / SUPABASE_KEY are not set")
        _sb = create_client(s.supabase_url, s.supabase_key)
    return _sb


def _bucket():
    return sb().storage.from_(get_settings().supabase_bucket)


# ---------- storage ----------

def upload(path: str, data: bytes, content_type: str) -> str:
    _bucket().upload(path, data, file_options={"content-type": content_type, "upsert": "true"})
    _url_cache.pop(path, None)
    return path


def remove_files(paths: list[str]) -> None:
    paths = [p for p in paths if p]
    if paths:
        _bucket().remove(paths)


def list_folder(path: str) -> list[dict]:
    """Every entry directly inside a storage folder (sub-folders have no `id`)."""
    out, offset, page = [], 0, 1000
    while True:
        rows = _bucket().list(path, {"limit": page, "offset": offset}) or []
        out += rows
        if len(rows) < page:
            return out
        offset += page


def signed_urls(paths: list[str]) -> dict[str, str]:
    """Signed URLs for private files, cached until shortly before they expire."""
    s = get_settings()
    now = time.time()
    out, missing = {}, []
    for p in {p for p in paths if p}:
        hit = _url_cache.get(p)
        if hit and hit[1] > now:
            out[p] = hit[0]
        else:
            missing.append(p)
    if missing:
        res = _bucket().create_signed_urls(missing, s.signed_url_seconds)
        for r in res or []:
            url = r.get("signedURL") or r.get("signedUrl")
            if url and r.get("path"):
                out[r["path"]] = url
                _url_cache[r["path"]] = (url, now + s.signed_url_seconds - 600)
    return out


def with_urls(items: list[dict]) -> list[dict]:
    urls = signed_urls([p for it in items for p in (it.get("image_path"), it.get("cutout_path"))])
    for it in items:
        it["image_url"] = urls.get(it.get("image_path"))
        it["cutout_url"] = urls.get(it.get("cutout_path")) or it["image_url"]
    return items


# ---------- items ----------

def list_items(category: str | None = None, clean: bool | None = None) -> list[dict]:
    q = sb().table("items").select("*").order("category").order("created_at", desc=True)
    if category:
        q = q.eq("category", category)
    if clean is not None:
        q = q.eq("is_clean", clean)
    return q.execute().data or []


def item_file_paths() -> set[str]:
    """All storage paths that a saved item points at."""
    rows = sb().table("items").select("image_path,cutout_path").execute().data or []
    return {p for r in rows for p in (r.get("image_path"), r.get("cutout_path")) if p}


def get_items(ids: list[str]) -> list[dict]:
    if not ids:
        return []
    return sb().table("items").select("*").in_("id", ids).execute().data or []


def get_item(item_id: str) -> dict | None:
    rows = get_items([item_id])
    return rows[0] if rows else None


def insert_item(data: dict) -> dict:
    return sb().table("items").insert(data).execute().data[0]


def update_item(item_id: str, data: dict) -> dict | None:
    rows = sb().table("items").update(data).eq("id", item_id).execute().data
    return rows[0] if rows else None


def delete_item(item_id: str) -> None:
    sb().table("items").delete().eq("id", item_id).execute()


def wash_all() -> int:
    rows = sb().table("items").update({"is_clean": True, "wears_since_wash": 0}).eq("is_clean", False).execute().data
    return len(rows or [])


# ---------- outfits ----------

def insert_outfit(data: dict) -> dict:
    return sb().table("outfits").insert(data).execute().data[0]


def get_outfit(outfit_id: str) -> dict | None:
    rows = sb().table("outfits").select("*").eq("id", outfit_id).execute().data
    return rows[0] if rows else None


def update_outfit(outfit_id: str, data: dict) -> None:
    sb().table("outfits").update(data).eq("id", outfit_id).execute()


def recent_worn_item_ids(days: int) -> set[str]:
    since = (date.today() - timedelta(days=days)).isoformat()
    rows = (
        sb().table("outfits").select("item_ids").eq("worn", True).gte("date", since).execute().data or []
    )
    return {i for r in rows for i in (r.get("item_ids") or [])}


def recent_suggestions(days: int, limit: int = 30) -> list[list[str]]:
    """Item ids of each outfit suggested in the last days, whether it was worn or not."""
    since = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    rows = (
        sb().table("outfits").select("item_ids").gte("created_at", since)
        .order("created_at", desc=True).limit(limit).execute().data or []
    )
    return [r.get("item_ids") or [] for r in rows]


def worn_item_ids_on(day: str, exclude_outfit_id: str) -> set[str]:
    """Items already counted as worn on that date by another outfit (e.g. day + evening outfit)."""
    rows = (
        sb().table("outfits").select("id,item_ids").eq("worn", True).eq("date", day).execute().data or []
    )
    return {i for r in rows if r["id"] != exclude_outfit_id for i in (r.get("item_ids") or [])}


def worn_history(limit: int = 14) -> list[dict]:
    return (
        sb().table("outfits").select("*").eq("worn", True)
        .order("date", desc=True).limit(limit).execute().data or []
    )
