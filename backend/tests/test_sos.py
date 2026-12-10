"""SOS handling. Claude's replies are faked here, so these tests cost nothing
and do not show how well Claude reads a message."""

import asyncio
import json
import sys
from pathlib import Path

import httpx2
import pytest
from anthropic import AsyncAnthropic, DefaultAsyncHttpxClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from app.sos import CannotRead, SosReader, SosReport  # noqa: E402
from test_relief import delivering, flood_at, run, team  # noqa: E402, F401

GOOD = {
    "asks_for_help": True, "language": "Tamil", "place_mentioned": "Velachery",
    "summary": "200 people are stuck without drinking water; two need insulin.",
    "nearest_shelter": "velachery", "people": 200, "vulnerable": ["2 diabetics"],
    "items": ["water", "medicine"], "needs_rescue": False, "urgency": "critical",
}


def report(**changes):
    return SosReport(**{**GOOD, **changes})


def reader(handler):
    return SosReader(AsyncAnthropic(
        api_key="test", base_url="https://claude.test", max_retries=0,
        http_client=DefaultAsyncHttpxClient(transport=httpx2.MockTransport(handler)),
    ))


def reply(text, stop_reason="end_turn"):
    return httpx2.Response(200, json={
        "id": "msg_1", "type": "message", "role": "assistant", "model": "claude-opus-5-5",
        "content": [{"type": "text", "text": text}] if text else [],
        "stop_reason": stop_reason, "stop_sequence": None,
        "usage": {"input_tokens": 1, "output_tokens": 1},
    })


# -- talking to Claude -----------------------------------------------------


def test_request_shape_and_reply():
    seen = {}

    def handler(request):
        seen.update(json.loads(request.content), beta=request.headers["anthropic-beta"])
        return reply(json.dumps(GOOD))

    result = asyncio.run(reader(handler).read("தண்ணி இல்ல"))
    assert result.nearest_shelter == "velachery" and result.people == 200
    assert seen["model"] == "claude-opus-5-5"
    assert seen["fallbacks"] == "default"
    assert "server-side-fallback-2026-07-01" in seen["beta"]
    assert seen["output_config"]["effort"] == "low"
    assert seen["output_config"]["format"]["type"] == "json_schema"
    assert "தண்ணி இல்ல" in seen["messages"][0]["content"]


@pytest.mark.parametrize("status,phrase", [(401, "set up"), (429, "too many"), (500, "error")])
def test_api_errors_become_plain_messages(status, phrase):
    body = {"type": "error", "error": {"type": "api_error", "message": "no"}}
    with pytest.raises(CannotRead, match=phrase):
        asyncio.run(reader(lambda _: httpx2.Response(status, json=body)).read("help"))


def test_no_internet():
    def handler(request):
        raise httpx2.ConnectError("offline", request=request)

    with pytest.raises(CannotRead, match="internet"):
        asyncio.run(reader(handler).read("help"))


def test_daily_limit_stops_calls(monkeypatch):
    monkeypatch.setattr("app.sos.DAILY_LIMIT", 2)
    calls = []
    claude = reader(lambda r: calls.append(r) or reply(json.dumps(GOOD)))
    for _ in range(2):
        asyncio.run(claude.read("help"))
    with pytest.raises(CannotRead, match="today"):
        asyncio.run(claude.read("help"))
    assert len(calls) == 2


def test_refusal_and_half_answer():
    for answer in (reply("", "refusal"), reply('{"asks_for_help": tr', "max_tokens")):
        with pytest.raises(CannotRead):
            asyncio.run(reader(lambda _, a=answer: a).read("help"))


def test_not_signed_in(monkeypatch, tmp_path):
    for name in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_PROFILE"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("ANTHROPIC_CONFIG_DIR", str(tmp_path))
    with pytest.raises(CannotRead, match="set up"):
        asyncio.run(SosReader().read("help"))


# -- acting on a report ----------------------------------------------------


def test_clear_sos_is_sent_and_closed(team):  # noqa: F811
    run(team, 60)
    sos = team.needs.receive(team.world, "...")
    team.sos_understood(sos, report())
    orders = [o for o in team.world.orders.values() if o.sos == sos.id]
    assert sos.status == "sending"
    assert {o.item: o.qty for o in orders} == {"water": 480, "medicine": 3}
    run(team, 240)
    assert sos.status == "helped"
    assert all(o.status == "delivered" for o in orders)


def test_critical_sos_jumps_the_queue(team):  # noqa: F811
    sos = team.needs.receive(team.world, "...")
    team.needs.step(team.world)  # six routine orders are now waiting too
    team.sos_understood(sos, report(items=["water"]))
    action = [m["text"] for m in reversed(team.world.feed) if "is taking" in m["text"]]
    assert "480 L of water" in action[0]
    assert delivering(team)


@pytest.mark.parametrize("change,phrase", [
    ({"nearest_shelter": None}, "where"),
    ({"people": None}, "how many"),
    ({"people": 0}, "how many"),
    ({"people": 5000}, "5,000"),
    ({"items": []}, "what they need"),
    ({"asks_for_help": False}, "may not be"),
])
def test_unclear_sos_waits_for_a_person(team, change, phrase):  # noqa: F811
    sos = team.needs.receive(team.world, "...")
    team.sos_understood(sos, report(**change))
    assert sos.status == "review" and phrase in sos.reason
    assert not [o for o in team.world.orders.values() if o.sos]
    team.sos_reviewed(sos, "adyar", 40, ["water"], False)
    assert sos.status == "sending"


def test_sos_to_a_cut_off_shelter_goes_by_boat(team):  # noqa: F811
    run(team, 1)
    flood_at(team, team.world.roads.node_xy[team.world.shelters["velachery"].node], 500)
    sos = team.needs.receive(team.world, "...")
    team.sos_understood(sos, report())
    boat = next(a for a in team.world.approvals.values() if a.kind == "boat")
    team.coordinator.decide(team.world, boat, True)
    run(team, 61)
    assert sos.status == "helped"
