from datetime import date
from typing import Literal

from pydantic import BaseModel, Field, field_validator

Category = Literal["top", "bottom", "dress", "outerwear", "shoes", "legwear", "accessory"]
STYLES = ("casual", "office", "sport", "elegant")
CATEGORIES = ("top", "bottom", "dress", "outerwear", "shoes", "legwear", "accessory")


WASH_AFTER_DEFAULTS = {"shoes": 15, "outerwear": 10, "bottom": 5, "accessory": 0, "legwear": 1}  # 0 = never


def default_wash_after(category: str) -> int:
    """How many wears before an item goes to the laundry, by category (editable per item)."""
    return WASH_AFTER_DEFAULTS.get(category, 2)


class GarmentTags(BaseModel):
    """What the vision model returns for one garment photo (also the editable item fields)."""

    category: Category = "top"
    subcategory: str = ""
    color: str = ""
    pattern: str = "solid"
    warmth_level: int = Field(3, ge=1, le=5)
    styles: list[str] = Field(default_factory=lambda: ["casual"])
    waterproof: bool = False
    notes: str = ""

    @field_validator("category", mode="before")
    @classmethod
    def _norm_category(cls, v):
        v = str(v or "").strip().lower()
        aliases = {
            "shirt": "top", "t-shirt": "top", "sweater": "top", "blouse": "top", "tops": "top",
            "pants": "bottom", "trousers": "bottom", "jeans": "bottom", "skirt": "bottom",
            "shorts": "bottom", "bottoms": "bottom", "skort": "bottom", "pants-skirt": "bottom",
            "pant skirt": "bottom", "skirt pants": "bottom", "culottes": "bottom",
            "jacket": "outerwear", "coat": "outerwear",
            "shoe": "shoes", "footwear": "shoes", "boots": "shoes", "sneakers": "shoes",
            "tights": "legwear", "pantyhose": "legwear", "stockings": "legwear", "socks": "legwear",
            "knee socks": "legwear", "hosiery": "legwear",
            "accessories": "accessory", "bag": "accessory", "scarf": "accessory", "hat": "accessory",
        }
        v = aliases.get(v, v)
        return v if v in CATEGORIES else "top"

    @field_validator("warmth_level", mode="before")
    @classmethod
    def _clamp_warmth(cls, v):
        try:
            return max(1, min(5, int(round(float(v)))))
        except (TypeError, ValueError):
            return 3

    @field_validator("styles", mode="before")
    @classmethod
    def _norm_styles(cls, v):
        if isinstance(v, str):
            v = [s.strip() for s in v.split(",")]
        out = [str(s).strip().lower() for s in (v or []) if str(s).strip().lower() in STYLES]
        return list(dict.fromkeys(out)) or ["casual"]


class ItemCreate(GarmentTags):
    image_path: str
    cutout_path: str | None = None
    wash_after: int = Field(2, ge=0, le=30)  # 0 = never goes to the laundry


class UploadDiscard(BaseModel):
    """Photos from /api/items/analyze that the user threw away instead of saving."""
    image_path: str
    cutout_path: str | None = None


class ItemUpdate(BaseModel):
    category: Category | None = None
    subcategory: str | None = None
    color: str | None = None
    pattern: str | None = None
    warmth_level: int | None = Field(None, ge=1, le=5)
    styles: list[str] | None = None
    waterproof: bool | None = None
    notes: str | None = None
    is_clean: bool | None = None
    wash_after: int | None = Field(None, ge=0, le=30)  # 0 = never


class Fetched(BaseModel):
    """An Open-Meteo answer the phone fetched for the server (the server's shared IP is rate-limited)."""
    url: str
    params: dict
    body: dict


class WeatherRequest(BaseModel):
    lat: float | None = None
    lon: float | None = None
    city: str | None = None
    day: date | None = None
    fetched: list[Fetched] | None = None  # None = the server fetches the weather itself


class Slot(BaseModel):
    time: str = ""  # "09:00-17:00" or "18:00"
    activity: str = ""


class GenerateRequest(BaseModel):
    lat: float | None = None
    lon: float | None = None
    city: str | None = None
    slots: list[Slot] = Field(default_factory=list)
    note: str = ""
    exclude_item_ids: list[str] = Field(default_factory=list)
    day: date | None = None  # plan for another day (None = today)
    anchor_item_id: str | None = None  # every outfit is built around this piece
    fetched: list[Fetched] | None = None  # weather fetched by the phone (see WeatherRequest)


class OutfitEdit(BaseModel):
    """The pieces of a suggested outfit after the user changed it."""
    item_ids: list[str] = Field(min_length=1, max_length=15)


class TripRequest(BaseModel):
    lat: float | None = None
    lon: float | None = None
    city: str | None = None
    start: date
    days: int = Field(3, ge=1, le=14)
    per_day: int = Field(1, ge=1, le=2)  # 2 = a daytime and an evening outfit
    note: str = ""
    fetched: list[Fetched] | None = None


class LoginRequest(BaseModel):
    password: str
