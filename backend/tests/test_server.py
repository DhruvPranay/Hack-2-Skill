"""Visitors must not affect each other, and bad requests must not do harm.

No test here uses the internet.
"""

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from app import main, rooms
from app.sos import CannotRead
from app.weather import WeatherError

ANNA, BALA = "visitor-anna", "visitor-bala"


@pytest.fixture
def web(monkeypatch):
    async def offline(_client):
        raise WeatherError("offline")

    async def no_claude(_self, _text):
        raise CannotRead("Claude isn't set up here.")

    monkeypatch.setattr(rooms, "fetch_live", offline)
    monkeypatch.setattr(rooms.SosReader, "read", no_claude)
    with TestClient(main.app) as client:
        yield client


class Visitor:
    """A browser tab: says which room it wants, then watches."""

    def __init__(self, web, room, **options):
        self.web, self.room = web, room
        self.connection = web.websocket_connect("/ws", **options)

    def __enter__(self):
        self.socket = self.connection.__enter__()
        self.socket.send_json({"room": self.room})
        return self

    def __exit__(self, *details):
        return self.connection.__exit__(*details)

    def state(self, wanted=lambda s: True):
        for _ in range(200):
            message = self.socket.receive_json()
            if message["type"] == "state" and wanted(message):
                return message
        raise AssertionError("that state never arrived")

    def post(self, path, body=None):
        return self.web.post(f"/api{path}", json=body, headers={"X-Room": self.room})

    def refused_with(self):
        with pytest.raises(WebSocketDisconnect) as refused:
            self.socket.receive_json()
        return refused.value.code


# -- separate rooms --------------------------------------------------------


def test_one_visitor_cannot_change_another(web):
    with Visitor(web, ANNA) as anna, Visitor(web, BALA) as bala:
        anna.state(), bala.state()
        assert anna.post("/floods/places/adyar").status_code == 201
        assert anna.post("/control", {"paused": True}).status_code == 204
        assert anna.post("/sos", {"text": "help"}).status_code == 202
        seen = anna.state(lambda s: s["paused"] and s["sos"] and s["sos"][0]["status"] == "review")
        assert "Adyar river" in [f["name"] for f in seen["floods"]]
        for _ in range(3):
            other = bala.state()
        assert len(other["floods"]) == 1 and not other["paused"] and not other["sos"]
        assert len(other["blocked"]) < len(seen["blocked"])


def test_reload_returns_to_the_same_run(web):
    with Visitor(web, ANNA) as anna:
        anna.state()
        anna.post("/floods/places/adyar")
    with Visitor(web, ANNA) as anna:
        assert len(anna.state()["floods"]) == 2


def test_actions_need_an_open_room(web):
    assert web.post("/api/reset", headers={"X-Room": "visitor-nobody"}).status_code == 409
    assert web.post("/api/reset").status_code == 422


def test_full_server_turns_people_away_but_reuses_empty_rooms(web, monkeypatch):
    monkeypatch.setattr(rooms, "MAX_ROOMS", 1)
    with Visitor(web, ANNA) as anna:
        anna.state()
        with Visitor(web, BALA) as bala:
            assert bala.refused_with() == main.BUSY
    with Visitor(web, BALA) as bala:
        bala.state()


# -- flooding known places -------------------------------------------------


def test_known_place_floods_once(web):
    with Visitor(web, ANNA) as anna:
        anna.state()
        assert anna.post("/floods/places/cooum").status_code == 201
        assert anna.post("/floods/places/cooum").status_code == 409
        assert anna.post("/floods/places/atlantis").status_code == 404


# -- protection ------------------------------------------------------------


def test_pages_and_errors_carry_protective_headers(web):
    for path in ("/api/health", "/api/nothing-here"):
        headers = web.get(path).headers
        assert "default-src 'none'" in headers["content-security-policy"]
        assert headers["x-content-type-options"] == "nosniff"
        assert headers["x-frame-options"] == "DENY"


def test_api_description_is_not_public(web):
    assert web.get("/openapi.json").status_code == 404
    assert web.get("/docs").status_code == 404


def test_other_sites_cannot_watch(web):
    with Visitor(web, ANNA, headers={"origin": "https://elsewhere.example"}) as anna:
        assert anna.refused_with() == main.REFUSED


@pytest.mark.parametrize("hello", ["not json", "{}", '{"room": "x"}', '{"room": "../../etc/passwd"}'])
def test_bad_hello_is_refused(web, hello):
    with web.websocket_connect("/ws") as socket:
        socket.send_text(hello)
        with pytest.raises(WebSocketDisconnect) as refused:
            socket.receive_json()
        assert refused.value.code == main.REFUSED


@pytest.mark.parametrize("corner", ["[NaN, 13.0]", "[Infinity, 13.0]", "[0, 0]", '["x", 13.0]'])
def test_impossible_coordinates_are_refused(web, corner):
    with Visitor(web, ANNA) as anna:
        anna.state()
        reply = web.post(
            "/api/floods", content=f'{{"ring": [[80.2, 13.0], [80.3, 13.0], {corner}]}}',
            headers={"X-Room": ANNA, "Content-Type": "application/json"},
        )
        assert reply.status_code == 422


def test_huge_requests_are_refused(web):
    assert web.post("/api/sos", content=b"x" * 200_000).status_code == 413


def test_rapid_requests_are_slowed(web, monkeypatch):
    monkeypatch.setattr(rooms, "ACTIONS_PER_SECOND", 0)
    with Visitor(web, ANNA) as anna:
        anna.state()
        codes = [anna.post("/control", {"speed": 1}).status_code for _ in range(rooms.ACTION_BURST + 1)]
    assert codes[:-1] == [204] * rooms.ACTION_BURST and codes[-1] == 429


def test_flood_and_message_limits(web, monkeypatch):
    monkeypatch.setattr(rooms, "MAX_FLOODS", 1)
    monkeypatch.setattr(rooms, "MAX_OPEN_SOS", 1)
    with Visitor(web, ANNA) as anna:
        anna.state()
        ring = [[80.20, 13.00], [80.21, 13.00], [80.21, 13.01]]
        assert anna.post("/floods", {"ring": ring}).status_code == 409
        assert anna.post("/sos", {"text": "help"}).status_code == 202
        assert anna.post("/sos", {"text": "help"}).status_code == 409


def test_health(web):
    assert web.get("/api/health").json() == {"ok": True}
