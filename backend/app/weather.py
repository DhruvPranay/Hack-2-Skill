"""Rainfall over the low-lying areas, live or replayed from a real storm.

Both come from Open-Meteo (free, no key). What matters for flooding is how much
falls over a day, so each reading covers 24 hours: the last 18 and the next 6.
"""

import json
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx2

from .scenario import WATCH_AREAS

FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
PAST_HOURS, NEXT_HOURS = 18, 6
INDIA = timezone(timedelta(hours=5, minutes=30))

# India Meteorological Department classes, in mm over 24 hours.
HEAVY, VERY_HEAVY, EXTREMELY_HEAVY = 64.5, 115.6, 204.5


def describe(total: float) -> str:
    if total >= EXTREMELY_HEAVY:
        return "extremely heavy"
    if total >= VERY_HEAVY:
        return "very heavy"
    if total >= HEAVY:
        return "heavy"
    return "light" if total >= 1 else "dry"


def centre(ring: list[list[float]]) -> tuple[float, float]:
    """Longitude, latitude."""
    return sum(p[0] for p in ring) / len(ring), sum(p[1] for p in ring) / len(ring)


def area_query() -> dict[str, str]:
    """One Open-Meteo request can cover every area at once."""
    points = [centre(ring) for *_, ring in WATCH_AREAS]
    return {
        "latitude": ",".join(f"{lat:.4f}" for _, lat in points),
        "longitude": ",".join(f"{lon:.4f}" for lon, _ in points),
        "hourly": "precipitation",
        "timezone": "Asia/Kolkata",
    }


@dataclass(frozen=True)
class Reading:
    at: str  # local time, ISO
    now: dict[str, float]  # area id -> mm in the last hour
    total: dict[str, float]  # area id -> mm over the 24-hour window

    @classmethod
    def at_hour(cls, times: list[str], rain: dict[str, list[float]], i: int) -> "Reading":
        window = slice(max(0, i + 1 - PAST_HOURS), i + 1 + NEXT_HOURS)
        return cls(
            times[i],
            {area: mm[i] for area, mm in rain.items()},
            {area: round(sum(mm[window]), 1) for area, mm in rain.items()},
        )


class WeatherError(Exception):
    pass


async def fetch_live(client: httpx2.AsyncClient) -> Reading:
    query = area_query() | {"past_hours": "24", "forecast_hours": "12"}
    this_hour = f"{datetime.now(INDIA):%Y-%m-%dT%H:00}"
    try:
        response = await client.get(FORECAST_URL, params=query, timeout=15)
        response.raise_for_status()
        places = response.json()
        times = places[0]["hourly"]["time"]
        rain = {
            area[0]: [mm or 0.0 for mm in place["hourly"]["precipitation"]]
            for area, place in zip(WATCH_AREAS, places, strict=True)
        }
        return Reading.at_hour(times, rain, times.index(this_hour))
    except (httpx2.HTTPError, ValueError, KeyError, IndexError, TypeError) as error:
        raise WeatherError(str(error)) from error


class Storm:
    """A recorded storm. The rain that really fell next stands in for a forecast."""

    def __init__(self, path: Path):
        raw = json.loads(path.read_text("utf-8"))
        self.name: str = raw["name"]
        self.times: list[str] = raw["times"]
        self.rain: dict[str, list[float]] = raw["rain"]
        self.first: int = self.times.index(raw["start"])
        self.last: int = len(self.times) - 1 - NEXT_HOURS

    def reading(self, hour: int) -> Reading:
        return Reading.at_hour(self.times, self.rain, min(hour, self.last))


def time_text(iso: str, with_date: bool) -> str:
    moment = datetime.fromisoformat(iso)
    return f"{moment.day} {moment:%b %Y, %H:%M}" if with_date else f"{moment:%H:%M}"
