"""Open-Meteo forecast + geocoding (free, no API key)."""

from __future__ import annotations

import re
from datetime import datetime

import httpx

FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
GEOCODE_URL = "https://geocoding-api.open-meteo.com/v1/search"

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


def geocode(city: str) -> dict | None:
    r = httpx.get(GEOCODE_URL, params={"name": city, "count": 1, "language": "en"}, timeout=15)
    r.raise_for_status()
    results = r.json().get("results") or []
    if not results:
        return None
    g = results[0]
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
    r = httpx.get(FORECAST_URL, params=params, timeout=15)
    r.raise_for_status()
    return r.json()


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


_TIME_RE = re.compile(r"(\d{1,2})(?::(\d{2}))?")


def parse_slot_hours(time_str: str) -> tuple[int, int] | None:
    """'09:00-17:00' -> (9, 17); '18:30' -> (18, 20) (assume ~2h); invalid -> None."""
    found = _TIME_RE.findall(time_str or "")
    if not found:
        return None
    start = int(found[0][0])
    end = int(found[1][0]) if len(found) > 1 else start + 2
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


def get_today(lat: float | None = None, lon: float | None = None, city: str | None = None) -> dict:
    label = None
    if (lat is None or lon is None) and city:
        g = geocode(city)
        if not g:
            raise ValueError(f"City not found: {city}")
        lat, lon, label = g["lat"], g["lon"], g["label"]
    if lat is None or lon is None:
        raise ValueError("Location required (GPS or city)")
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
