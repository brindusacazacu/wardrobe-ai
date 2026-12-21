"""Open-Meteo forecast + geocoding (free, no API key)."""

from __future__ import annotations

import re
from datetime import date, datetime, timedelta

import logging
import time
from contextlib import contextmanager
from contextvars import ContextVar
from urllib.parse import urlencode

import httpx

log = logging.getLogger("dulap.weather")

FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
GEOCODE_URL = "https://geocoding-api.open-meteo.com/v1/search"
ARCHIVE_URL = "https://archive-api.open-meteo.com/v1/archive"
FORECAST_DAYS_MAX = 16  # Open-Meteo forecasts up to 16 days ahead; later trip days use last year's weather

# WMO weather codes -> short description
WMO = {
    0: "clear", 1: "mostly clear", 2: "partly cloudy", 3: "overcast",
    45: "fog", 48: "fog", 51: "light drizzle", 53: "drizzle", 55: "heavy drizzle",
    56: "freezing drizzle", 57: "freezing drizzle", 61: "light rain", 63: "rain", 65: "heavy rain",
    66: "freezing rain", 67: "freezing rain", 71: "light snow", 73: "snow", 75: "heavy snow",
    77: "snow grains", 80: "rain showers", 81: "rain showers", 82: "violent showers",
    85: "snow showers", 86: "snow showers", 95: "thunderstorm", 96: "thunderstorm with hail",
    99: "thunderstorm with hail",
}


class WeatherError(Exception):
    """Open-Meteo could not be reached or refused the request; the message says why, for the user."""


class NeedFetch(Exception):
    """In phone mode: this Open-Meteo request must be made by the phone, then the call repeated."""

    def __init__(self, url: str, params: dict):
        super().__init__(url)
        self.request = {"url": url, "params": params}


# Open-Meteo limits requests per IP, and a free Render server shares its IP with many other apps, so the
# shared daily limit runs out (429). The phone has its own IP: it makes the requests the server asks for
# and sends the answers back (see from_phone). None = the server fetches itself.
_from_phone: ContextVar[dict | None] = ContextVar("weather_from_phone", default=None)


def _request_key(url: str, params: dict) -> str:
    return url + "?" + urlencode(sorted((str(k), str(v)) for k, v in params.items()))


@contextmanager
def from_phone(fetched: list[dict]):
    """Within this block, Open-Meteo answers come only from `fetched` ([{url, params, body}] made by the
    phone); a request not among them raises NeedFetch."""
    token = _from_phone.set({_request_key(f["url"], f["params"]): f["body"] for f in fetched})
    try:
        yield
    finally:
        _from_phone.reset(token)


def _get(url: str, params: dict, timeout: float = 15) -> dict:
    """GET an Open-Meteo endpoint; one retry for hiccups (timeouts, 5xx, 429)."""
    phone = _from_phone.get()
    if phone is not None:
        body = phone.get(_request_key(url, params))
        if body is None:
            raise NeedFetch(url, params)
        if not isinstance(body, dict) or body.get("error"):
            raise WeatherError("The weather service answered: " + str((body or {}).get("reason") or "an error"))
        return body
    for attempt in (1, 2):
        try:
            r = httpx.get(url, params=params, timeout=timeout)
        except httpx.HTTPError as e:
            log.warning("Open-Meteo request failed (%s): %r", url, e)
            if attempt == 2:
                raise WeatherError(f"Could not reach the weather service ({type(e).__name__}). Please try again.")
            time.sleep(1)
            continue
        if r.status_code < 400:
            return r.json()
        try:
            reason = r.json().get("reason") or ""
        except ValueError:
            reason = r.text[:200]
        log.warning("Open-Meteo answered %s for %s: %s", r.status_code, r.url, reason)
        if attempt == 2 or not (r.status_code == 429 or r.status_code >= 500):
            raise WeatherError(f"The weather service answered {r.status_code}"
                               + (f": {reason}" if reason else "") + ". Please try again later.")
        time.sleep(1)
    raise AssertionError("unreachable")


def geocode(city: str) -> dict | None:
    # Romanian: in English, "București" / "Bucuresti" only find the Bucureștii Noi neighbourhood
    results = _get(GEOCODE_URL, {"name": city, "count": 5, "language": "ro"}).get("results") or []
    if not results:
        return None
    # a town or city, not a neighbourhood (PPLX) or an airport, when there is one
    towns = [r for r in results if str(r.get("feature_code") or "").startswith("PPL") and r.get("feature_code") != "PPLX"]
    g = (towns or results)[0]
    label = ", ".join(x for x in [g.get("name"), g.get("country")] if x)
    return {"lat": g["latitude"], "lon": g["longitude"], "label": label}


def fetch_forecast(lat: float, lon: float) -> dict:
    params = {
        "latitude": lat,
        "longitude": lon,
        "hourly": "temperature_2m,apparent_temperature,precipitation_probability,precipitation,weather_code,wind_speed_10m",
        "daily": "temperature_2m_max,temperature_2m_min,sunrise,sunset",
        "timezone": "auto",
        "forecast_days": 2,
    }
    return _get(FORECAST_URL, params)


def today_hours(forecast: dict, day: str | None = None, start_hour: int = 6, end_hour: int = 23) -> list[dict]:
    """Extract hourly rows for one local day (default: first day in the forecast)."""
    h = forecast.get("hourly") or {}
    times = h.get("time") or []
    if not times:
        return []
    day = day or times[0][:10]
    rows = []
    for i, t in enumerate(times):
        if not t.startswith(day):
            continue
        hour = int(t[11:13])
        if hour < start_hour or hour > end_hour:
            continue
        code = _at(h, "weather_code", i)
        rows.append({
            "hour": hour,
            "temp": _at(h, "temperature_2m", i),
            "feels": _at(h, "apparent_temperature", i),
            "precip_prob": _at(h, "precipitation_probability", i) or 0,
            "precip": _at(h, "precipitation", i) or 0,
            "wind": _at(h, "wind_speed_10m", i),
            "code": code,
            "desc": WMO.get(code, ""),
        })
    return rows


def _at(h: dict, key: str, i: int):
    arr = h.get(key) or []
    return arr[i] if i < len(arr) else None


def summarize(rows: list[dict]) -> dict:
    if not rows:
        return {}
    temps = [r["temp"] for r in rows if r["temp"] is not None]
    feels = [r["feels"] for r in rows if r["feels"] is not None] or temps
    probs = [r["precip_prob"] for r in rows]
    winds = [r["wind"] for r in rows if r["wind"] is not None]
    rainy = [r["hour"] for r in rows if r["precip_prob"] >= 40 or r["precip"] >= 0.3]
    descs = [r["desc"] for r in rows if r["desc"]]
    return {
        "temp_min": round(min(temps), 1),
        "temp_max": round(max(temps), 1),
        "feels_min": round(min(feels), 1),
        "feels_max": round(max(feels), 1),
        "precip_prob_max": max(probs) if probs else 0,
        "rain_hours": rainy,
        "wind_max": round(max(winds), 1) if winds else None,
        "conditions": max(set(descs), key=descs.count) if descs else "",
    }


_RANGE_SPLIT_RE = re.compile(r"\s*(?:-|–|—|,|;|/|\bto\b|\s)\s*", re.I)
_ONE_TIME_RE = re.compile(r"^(\d{1,2})(?:[:.h]?(\d{2}))?$", re.I)


def parse_times(time_str: str) -> list[tuple[int, int]] | None:
    """'16.00,20.00' / '16-20' / '1600 2000' / '9:30' -> [(16, 0), (20, 0)] etc.; anything else -> None."""
    parts = [p for p in _RANGE_SPLIT_RE.split((time_str or "").strip()) if p]
    if not 1 <= len(parts) <= 2:
        return None
    out = []
    for p in parts:
        m = _ONE_TIME_RE.match(p)
        if not m:
            return None
        h, mi = int(m.group(1)), int(m.group(2) or 0)
        if h > 24 or mi > 59 or (h == 24 and mi):
            return None
        out.append((h, mi))
    return out


def parse_slot_hours(time_str: str) -> tuple[int, int] | None:
    """'09:00-17:00' -> (9, 17); '18:30' -> (18, 20) (assume ~2h); invalid -> None."""
    times = parse_times(time_str)
    if not times:
        return None
    start = times[0][0]
    end = times[1][0] if len(times) > 1 else start + 2
    if not (0 <= start <= 23):
        return None
    end = max(start, min(end, 23))
    return start, end


def slot_weather(rows: list[dict], time_str: str) -> dict | None:
    rng = parse_slot_hours(time_str)
    if not rng:
        return None
    sel = [r for r in rows if rng[0] <= r["hour"] <= rng[1]]
    if not sel:
        return None
    s = summarize(sel)
    return {k: s[k] for k in ("temp_min", "temp_max", "feels_min", "precip_prob_max", "conditions")}


def resolve_location(lat: float | None, lon: float | None, city: str | None) -> tuple[float, float, str | None]:
    label = None
    if (lat is None or lon is None) and city:
        g = geocode(city)
        if not g:
            raise ValueError(f"City not found: {city}")
        lat, lon, label = g["lat"], g["lon"], g["label"]
    if lat is None or lon is None:
        raise ValueError("Location required (GPS or city)")
    return lat, lon, label


def get_today(lat: float | None = None, lon: float | None = None, city: str | None = None) -> dict:
    lat, lon, label = resolve_location(lat, lon, city)
    fc = fetch_forecast(lat, lon)
    rows = today_hours(fc)
    times = (fc.get("hourly") or {}).get("time") or []
    return {
        "lat": lat,
        "lon": lon,
        "label": label or f"{lat:.2f}, {lon:.2f}",
        "date": times[0][:10] if times else datetime.now().date().isoformat(),
        "hours": rows,
        "summary": summarize(rows),
    }


def get_day(lat: float | None = None, lon: float | None = None, city: str | None = None,
            day: date | None = None) -> dict:
    """Hourly forecast for one day: today when day is None, else a date up to FORECAST_DAYS_MAX - 1 days ahead.
    The caller checks the range against the user's own "today" (the server may be in another time zone)."""
    if day is None:
        return get_today(lat, lon, city)
    lat, lon, label = resolve_location(lat, lon, city)
    fc = _fetch_range(FORECAST_URL, lat, lon, day, day, FORECAST_HOURLY)
    rows = today_hours(fc, day.isoformat())
    if not rows:
        raise ValueError(f"No forecast for {day.isoformat()} yet. Pick a day within the next {FORECAST_DAYS_MAX - 1} days.")
    return {
        "lat": lat,
        "lon": lon,
        "label": label or f"{lat:.2f}, {lon:.2f}",
        "date": day.isoformat(),
        "hours": rows,
        "summary": summarize(rows),
    }


# ---------- trips (several days) ----------

FORECAST_HOURLY = "temperature_2m,apparent_temperature,precipitation_probability,precipitation,weather_code,wind_speed_10m"
ARCHIVE_HOURLY = "temperature_2m,apparent_temperature,precipitation,weather_code,wind_speed_10m"


def last_year(d: date) -> date:
    try:
        return d.replace(year=d.year - 1)
    except ValueError:  # 29 February
        return d.replace(year=d.year - 1, day=28)


def _fetch_range(url: str, lat: float, lon: float, start: date, end: date, hourly: str) -> dict:
    params = {"latitude": lat, "longitude": lon, "hourly": hourly, "timezone": "auto",
              "start_date": start.isoformat(), "end_date": end.isoformat()}
    return _get(url, params, timeout=20)


def split_days(days: list[date], today: date) -> tuple[list[date], list[date]]:
    """(days the forecast covers, days too far ahead that use last year's weather)."""
    horizon = today + timedelta(days=FORECAST_DAYS_MAX - 1)
    return [d for d in days if d <= horizon], [d for d in days if d > horizon]


def get_trip(lat: float | None, lon: float | None, city: str | None, start: date, n_days: int,
             today: date | None = None) -> dict:
    """Daytime weather summary for each trip day. Days beyond the forecast use the same dates last year
    (marked "estimate": true)."""
    lat, lon, label = resolve_location(lat, lon, city)
    days = [start + timedelta(days=i) for i in range(n_days)]
    near, far = split_days(days, today or date.today())
    out: dict[date, dict] = {}
    if near:
        fc = _fetch_range(FORECAST_URL, lat, lon, near[0], near[-1], FORECAST_HOURLY)
        for d in near:
            out[d] = {"date": d.isoformat(), "estimate": False, "summary": summarize(today_hours(fc, d.isoformat()))}
    if far:
        ar = _fetch_range(ARCHIVE_URL, lat, lon, last_year(far[0]), last_year(far[-1]), ARCHIVE_HOURLY)
        for d in far:
            rows = today_hours(ar, last_year(d).isoformat())
            out[d] = {"date": d.isoformat(), "estimate": True, "summary": summarize(rows)}
    return {"lat": lat, "lon": lon, "label": label or f"{lat:.2f}, {lon:.2f}", "days": [out[d] for d in days]}
