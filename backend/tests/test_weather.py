"""Rain, live and replayed. No test here uses the internet."""

import asyncio
import sys
from datetime import datetime, timedelta
from pathlib import Path

import httpx2
import pytest
from shapely.geometry import Point

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from app.scenario import WATCH_AREAS  # noqa: E402
from app.weather import INDIA, Reading, Storm, WeatherError, fetch_live  # noqa: E402
from test_relief import BACKEND, ahead, assert_safe, delivering, run, team  # noqa: E402, F401

STORM = Storm(BACKEND / "data" / "storm.json")
IDS = [a[0] for a in WATCH_AREAS]


def reading(**totals):
    everywhere = totals.pop("everywhere", 0)
    total = {i: totals.get(i.replace("-", "_"), everywhere) for i in IDS}
    return Reading("2023-12-04T06:00", {i: 1.0 for i in IDS}, total)


def closing(world):
    return {a.ref: a for a in world.approvals.values() if a.kind == "close_area"}


# -- reading the data ------------------------------------------------------


def live(handler):
    async def go():
        async with httpx2.AsyncClient(transport=httpx2.MockTransport(handler)) as client:
            return await fetch_live(client)
    return asyncio.run(go())


def test_live_reading_uses_18_past_and_6_coming_hours():
    this_hour = datetime.now(INDIA).replace(minute=0, second=0, microsecond=0, tzinfo=None)
    times = [this_hour + timedelta(hours=h) for h in range(-25, 12)]
    # 1 mm an hour up to now, 10 mm an hour afterwards.
    mm = [1.0 if t <= this_hour else 10.0 for t in times]
    place = {"hourly": {"time": [f"{t:%Y-%m-%dT%H:%M}" for t in times], "precipitation": mm}}
    result = live(lambda _: httpx2.Response(200, json=[place] * len(IDS)))
    assert result.total == {i: 18 + 60 for i in IDS}
    assert result.now[IDS[0]] == 1.0
    assert result.at == f"{this_hour:%Y-%m-%dT%H:%M}"


@pytest.mark.parametrize("response", [
    httpx2.Response(500), httpx2.Response(200, text="oops"), httpx2.Response(200, json=[]),
])
def test_bad_weather_reply(response):
    with pytest.raises(WeatherError):
        live(lambda _: response)


# -- acting on rain --------------------------------------------------------


def test_light_rain_changes_nothing(team):  # noqa: F811
    team.rain(reading(everywhere=40))
    assert not team.world.risks and not team.world.approvals
    assert team.world.weather["word"] == "light"


def test_heavy_rain_marks_risk_but_keeps_roads_open(team):  # noqa: F811
    team.rain(reading(adyar=80))
    assert list(team.world.risks) == ["adyar"]
    assert not team.world.roads.blocked and team.world.roads.caution
    assert not closing(team.world)


def test_flood_level_rain_asks_before_closing(team):  # noqa: F811
    team.rain(reading(adyar=170))
    assert not team.world.floods
    team.decide(closing(team.world)["adyar"], True)
    assert [f.name for f in team.world.floods.values()] == ["Adyar river"]
    assert not team.world.risks and team.world.roads.blocked
    team.rain(reading(adyar=180))
    assert not closing(team.world)


def test_keep_open_is_respected_until_the_rain_drops(team):  # noqa: F811
    team.rain(reading(adyar=170))
    team.decide(closing(team.world)["adyar"], False)
    team.rain(reading(adyar=190))
    assert not closing(team.world)
    team.rain(reading(adyar=90))
    team.rain(reading(adyar=170))
    assert "adyar" in closing(team.world)


def test_question_and_risk_go_when_rain_stops(team):  # noqa: F811
    team.rain(reading(adyar=170))
    team.rain(reading())
    assert not team.world.approvals and not team.world.risks


def test_clearing_a_weather_flood_is_not_undone(team):  # noqa: F811
    team.rain(reading(adyar=170))
    team.decide(closing(team.world)["adyar"], True)
    team.clear_flood(next(iter(team.world.floods.values())))
    team.rain(reading(adyar=175))
    assert not closing(team.world) and not team.world.floods


def test_truck_steers_away_from_a_risky_area(team, monkeypatch):  # noqa: F811
    run(team, 2)
    truck = max(delivering(team), key=lambda t: t.km_left())
    roads = team.world.roads
    shape = Point(ahead(truck, 2500)).buffer(350)
    ring = [roads.to_lonlat(x, y) for x, y in shape.exterior.coords]
    monkeypatch.setattr("app.agents.WATCH_AREAS", [("low", "Low ground", 500, ring)])
    before = truck.xy
    assert truck.route_hits([shape])
    team.rain(Reading("2023-12-04T06:00", {"low": 1.0}, {"low": 80}))
    assert truck.xy == before and truck.moving
    assert not truck.route_hits([shape]), "the truck should go round while it still can"
    assert truck.abandoned and truck.reroutes == 1
    assert any("safer road" in m["text"] for m in team.world.feed)
    assert not roads.blocked


@pytest.mark.parametrize("approve", [True, False])
def test_whole_storm(team, approve):  # noqa: F811
    team.play_storm(STORM)
    asked = []
    for _ in range(600):
        run(team, 0.5)
        for area, approval in closing(team.world).items():
            asked.append(area)
            team.decide(approval, approve)
        for approval in list(team.world.approvals.values()):
            team.decide(approval, True)
        assert_safe(team.world)
    assert asked == ["vyasarpadi", "velachery-lake", "adyar", "cooum"]
    assert len(team.world.floods) == (4 if approve else 0)
    assert not team.world.risks  # dry again by the end
    assert team.world.weather["at"] == "5 Dec 2023, 17:00"


def test_stopping_a_replay_forgets_its_rain(team):  # noqa: F811
    team.play_storm(STORM)
    run(team, 40)
    assert team.world.risks and closing(team.world)
    team.play_storm(None)
    assert not team.world.risks and not closing(team.world) and team.world.weather is None


def test_losing_the_internet_keeps_the_last_reading(team):  # noqa: F811
    team.rain(reading(everywhere=40))
    team.rain_unavailable()
    assert team.world.weather["total"] == 40 and team.world.weather["problem"]
