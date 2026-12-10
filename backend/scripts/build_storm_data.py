"""Download the rain from Cyclone Michaung (December 2023), once.

Writes data/storm.json so the replay needs no internet. The figures are
Open-Meteo's historical weather-model estimates, not rain-gauge readings.

Run:  python backend/scripts/build_storm_data.py
"""

import json
import sys
from pathlib import Path

import httpx2

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))

from app.scenario import WATCH_AREAS  # noqa: E402
from app.weather import area_query  # noqa: E402

ARCHIVE_URL = "https://archive-api.open-meteo.com/v1/archive"


def main():
    query = area_query() | {"start_date": "2023-12-02", "end_date": "2023-12-05"}
    response = httpx2.get(ARCHIVE_URL, params=query, timeout=60)
    response.raise_for_status()
    places = response.json()
    storm = {
        "name": "Cyclone Michaung",
        "source": "Open-Meteo historical weather API",
        "start": "2023-12-03T22:00",  # just before the worst of the rain
        "times": places[0]["hourly"]["time"],
        "rain": {
            area[0]: place["hourly"]["precipitation"]
            for area, place in zip(WATCH_AREAS, places, strict=True)
        },
    }
    (BACKEND / "data" / "storm.json").write_text(json.dumps(storm), "utf-8")
    for area, mm in storm["rain"].items():
        print(area, round(sum(mm)), "mm in total")


if __name__ == "__main__":
    main()
