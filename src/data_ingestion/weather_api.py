"""Live Weather API client using Open-Meteo with resilient caching and fallback."""

from __future__ import annotations

import math
import time
from typing import Any

import requests

from src.config import WEATHER_CITY, WEATHER_LAT, WEATHER_LON

_WEATHER_CACHE: dict[str, Any] = {
    "timestamp": 0.0,
    "data": None,
}
_CACHE_TTL_SECONDS = 300


def _wmo_description(code: int | None) -> str:
    if code is None:
        return "Clear"
    if code == 0:
        return "Clear Sky"
    if code in (1, 2, 3):
        return "Partly Cloudy"
    if code in (45, 48):
        return "Foggy"
    if code in (51, 53, 55, 61, 63, 65, 80, 81, 82):
        return "Rain / Showers"
    if code in (95, 96, 99):
        return "Thunderstorm"
    return "Cloudy"


def get_live_weather(force_refresh: bool = False) -> dict[str, Any]:
    """Fetch live temperature and conditions from Open-Meteo, with synthetic fallback."""
    now = time.time()
    if (
        not force_refresh
        and _WEATHER_CACHE["data"] is not None
        and (now - _WEATHER_CACHE["timestamp"]) < _CACHE_TTL_SECONDS
    ):
        return _WEATHER_CACHE["data"]

    url = (
        "https://api.open-meteo.com/v1/forecast"
        f"?latitude={WEATHER_LAT}&longitude={WEATHER_LON}"
        "&current=temperature_2m,relative_humidity_2m,weather_code"
        "&timezone=auto"
    )
    try:
        resp = requests.get(url, timeout=4.0)
        resp.raise_for_status()
        payload = resp.json()
        current = payload.get("current", {})
        temp = float(current.get("temperature_2m", 26.0))
        humidity = float(current.get("relative_humidity_2m", 58.0))
        code = current.get("weather_code")
        result = {
            "city": WEATHER_CITY,
            "temperature_c": round(temp, 1),
            "humidity_pct": round(humidity, 1),
            "condition": _wmo_description(code),
            "source": "open_meteo_live",
            "fetched_at": current.get("time"),
        }
        _WEATHER_CACHE["timestamp"] = now
        _WEATHER_CACHE["data"] = result
        return result
    except Exception:
        # Diurnal fallback curve if offline or API unreachable
        hour = time.localtime().tm_hour
        fallback_temp = round(25.0 + 4.5 * math.sin((hour - 9) * math.pi / 12), 1)
        result = {
            "city": WEATHER_CITY,
            "temperature_c": fallback_temp,
            "humidity_pct": 60.0,
            "condition": "Simulated Clear (Offline Fallback)",
            "source": "synthetic_fallback",
            "fetched_at": None,
        }
        _WEATHER_CACHE["timestamp"] = now
        _WEATHER_CACHE["data"] = result
        return result
