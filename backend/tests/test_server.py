"""Visitors must not affect each other. No test here uses the internet."""

import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import main  # noqa: E402
from app.sos import CannotRead  # noqa: E402
from app.weather import WeatherError  # noqa: E402

ANNA, BALA = "visitor-anna", "visitor-bala"


@pytest.fixture
def web(monkeypatch):
    async def offline(_client):
        raise WeatherError("offline")

    async def no_claude(_self, _text):
        raise CannotRead("Claude isn't set up here.")

    monkeypatch.setattr(main, "fetch_live", offline)
    monkeypatch.setattr(main.SosReader, "read", no_claude)
    with TestClient(main.app) as client:
        yield client


def watch(web, room):
    return web.websocket_connect(f"/ws?room={room}")


def state(socket, wanted=lambda s: True):
    for _ in range(200):
        message = socket.receive_json()
        if message["type"] == "state" and wanted(message):
            return message
    raise AssertionError("that state never arrived")


def post(web, room, path, body=None):
    return web.post(f"/api{path}", json=body, headers={"X-Room": room})


def test_one_visitor_cannot_change_another(web):
    with watch(web, ANNA) as anna, watch(web, BALA) as bala:
        state(anna), state(bala)
        assert post(web, ANNA, "/floods/adyar").status_code == 201
        assert post(web, ANNA, "/control", {"paused": True}).status_code == 204
        assert post(web, ANNA, "/sos", {"text": "help"}).status_code == 202
        seen = state(anna, lambda s: s["paused"] and s["sos"] and s["sos"][0]["status"] == "review")
        assert "Adyar river" in [f["name"] for f in seen["floods"]]
        for _ in range(3):
            other = state(bala)
        assert len(other["floods"]) == 1 and not other["paused"] and not other["sos"]
        assert len(other["blocked"]) < len(seen["blocked"])


def test_reload_returns_to_the_same_run(web):
    with watch(web, ANNA) as anna:
        state(anna)
        post(web, ANNA, "/floods/adyar")
    with watch(web, ANNA) as anna:
        assert len(state(anna)["floods"]) == 2


def test_actions_need_an_open_room(web):
    assert post(web, "visitor-nobody", "/reset").status_code == 409
    assert web.post("/api/reset").status_code == 422


def test_full_server_turns_people_away_but_reuses_empty_rooms(web, monkeypatch):
    monkeypatch.setattr(main, "MAX_ROOMS", 1)
    with watch(web, ANNA) as anna:
        state(anna)
        with watch(web, BALA) as bala, pytest.raises(WebSocketDisconnect) as refused:
            bala.receive_json()
        assert refused.value.code == 1013
    with watch(web, BALA) as bala:
        state(bala)


def test_flood_limit(web, monkeypatch):
    monkeypatch.setattr(main, "MAX_FLOODS", 1)
    with watch(web, ANNA) as anna:
        state(anna)
        ring = [[80.20, 13.00], [80.21, 13.00], [80.21, 13.01]]
        assert post(web, ANNA, "/floods", {"ring": ring}).status_code == 409


def test_health(web):
    assert web.get("/api/health").json() == {"ok": True}
