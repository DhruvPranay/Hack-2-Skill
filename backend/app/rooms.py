"""Each visitor gets a room: their own simulation, safe from everyone else's clicks."""

import asyncio
import logging
import os
import time
from pathlib import Path

import httpx2
from fastapi import WebSocket
from shapely import make_valid
from shapely.geometry import MultiPolygon, Polygon

from . import scenario
from .agents import ReliefTeam
from .roads import RoadNetwork
from .sos import CannotRead, SosReader
from .weather import Reading, Storm, WeatherError, fetch_live
from .world import MINUTES_PER_SECOND, Sos, World

log = logging.getLogger("relief")
DATA = Path(__file__).resolve().parents[1] / "data"

TICK_SECONDS = 0.1
MAX_STEP_SECONDS = 1  # a slow server catches up in steps no longer than this
MIN_FLOOD_M2 = 5_000
WEATHER_SECONDS = 600
WEATHER_RETRY_SECONDS = 60
# Limits that keep a small public server standing.
MAX_ROOMS = int(os.environ.get("MAX_ROOMS", "20"))
ROOM_IDLE_SECONDS = 600  # come back within this time and carry on where you were
MAX_TABS = 5  # browser tabs watching one room
MAX_FLOODS = 20
MAX_OPEN_SOS = 20
ACTION_BURST, ACTIONS_PER_SECOND = 20, 3


class NotAllowed(Exception):
    """The request makes sense, but not right now. The text is shown to the visitor."""


class TooSmall(ValueError):
    """A drawn flood with no real area."""


class Room:
    """One visitor's simulation. Nobody else's clicks can change it."""

    def __init__(self, hub: "Hub"):
        self.hub = hub
        self.roads = hub.roads.fork()
        self.clients: set[WebSocket] = set()
        self.left_at = time.monotonic()  # when the last browser went away
        self.actions, self.refilled_at = float(ACTION_BURST), time.monotonic()
        self.reset()
        self.task = asyncio.create_task(self.run())

    def reset(self) -> None:
        self.roads.set_floods([])
        self.world = World(self.roads)
        self.team = ReliefTeam(self.world)
        name, ring = scenario.OPENING_FLOOD
        self.team.add_flood(ring, self.polygon(ring), name)
        self.live_rain()

    # -- limits ------------------------------------------------------------

    def spend_action(self) -> bool:
        """False when this visitor is sending changes faster than anyone can click."""
        now = time.monotonic()
        self.actions = min(ACTION_BURST, self.actions + (now - self.refilled_at) * ACTIONS_PER_SECOND)
        self.refilled_at = now
        if self.actions < 1:
            return False
        self.actions -= 1
        return True

    def join(self, client: WebSocket) -> bool:
        if len(self.clients) >= MAX_TABS:
            return False
        self.clients.add(client)
        return True

    def leave(self, client: WebSocket) -> None:
        self.clients.discard(client)
        self.left_at = time.monotonic()

    # -- weather -----------------------------------------------------------

    def live_rain(self) -> None:
        """Show the latest live reading. A replay carries on undisturbed."""
        if self.team.storm:
            return
        if self.hub.live:
            self.team.rain(self.hub.live)
        if self.hub.live_failed:
            self.team.rain_unavailable()

    def play_storm(self, on: bool) -> None:
        if on:
            self.team.play_storm(self.hub.storm)
        elif self.team.storm:
            self.team.play_storm(None)
            self.live_rain()

    # -- floods ------------------------------------------------------------

    def polygon(self, ring: list[list[float]]) -> Polygon:
        """Hand-drawn loops can cross themselves; keep the largest clean piece."""
        shape = make_valid(Polygon([self.roads.to_xy(lon, lat) for lon, lat in ring]))
        parts = [g for g in getattr(shape, "geoms", [shape]) if isinstance(g, (Polygon, MultiPolygon))]
        flat = [p for g in parts for p in getattr(g, "geoms", [g])]
        area = max(flat, key=lambda p: p.area, default=Polygon())
        if area.area < MIN_FLOOD_M2:
            raise TooSmall("That flood zone is too small. Draw a larger loop.")
        return area

    def check_flood_limit(self) -> None:
        if len(self.world.floods) >= MAX_FLOODS:
            raise NotAllowed("That's the most floods the map can hold. Clear one first.")

    # -- SOS messages ------------------------------------------------------

    def receive_sos(self, text: str) -> Sos:
        """File the message at once; Claude reads it while the trucks keep moving."""
        if sum(s.status in ("reading", "review") for s in self.world.sos.values()) >= MAX_OPEN_SOS:
            raise NotAllowed("Deal with the waiting messages first.")
        sos = self.team.needs.receive(self.world, text)
        job = asyncio.create_task(self._read_sos(self.team, sos))
        self.hub.jobs.add(job)
        job.add_done_callback(self.hub.jobs.discard)
        return sos

    async def _read_sos(self, team: ReliefTeam, sos: Sos) -> None:
        # `team` is kept so a reply that lands after Restart can't touch the new run.
        try:
            team.sos_understood(sos, await self.hub.reader.read(sos.text))
        except CannotRead as error:
            team.needs.cannot_read(team.world, sos, str(error))
        except Exception:
            # Whatever went wrong, a person must still see the message.
            log.exception("reading an SOS failed")
            team.needs.cannot_read(team.world, sos, "Something went wrong while reading this.")

    # -- running -----------------------------------------------------------

    async def send_all(self, message: dict) -> None:
        for client in list(self.clients):
            try:
                await asyncio.wait_for(client.send_json(message), timeout=2)
            except Exception:
                self.leave(client)

    async def run(self) -> None:
        """Advance by the time that really passed. Holds still while nobody watches."""
        sent_version, sent_at, last = None, 0.0, time.monotonic()
        while True:
            started = time.monotonic()
            passed, last = min(started - last, MAX_STEP_SECONDS), started
            if self.clients:
                try:
                    if not self.world.paused:
                        self.team.advance(passed * MINUTES_PER_SECOND * self.world.speed)
                    key = (id(self.world), self.world.version)
                    if key != sent_version or started - sent_at >= 1:
                        sent_version, sent_at = key, started
                        await self.send_all(self.world.state_view())
                    else:
                        await self.send_all(self.world.tick_view())
                except Exception:
                    log.exception("simulation step failed")
            await asyncio.sleep(max(0.01, TICK_SECONDS - (time.monotonic() - started)))


class Hub:
    """What every room shares: the roads, the weather and the link to Claude."""

    def __init__(self):
        self.roads = RoadNetwork(DATA / "roads.json")
        self.storm = Storm(DATA / "storm.json")
        self.reader = SosReader()
        self.live: Reading | None = None
        self.live_failed = False
        self.jobs: set[asyncio.Task] = set()
        self.rooms: dict[str, Room] = {}

    def open_room(self, room_id: str) -> Room | None:
        """The visitor's room, made if needed. None when the server is full."""
        self.close_rooms(ROOM_IDLE_SECONDS)
        if room_id not in self.rooms:
            if len(self.rooms) >= MAX_ROOMS:
                self.close_rooms(0)
            if len(self.rooms) >= MAX_ROOMS:
                return None
            self.rooms[room_id] = Room(self)
        return self.rooms[room_id]

    def close_rooms(self, idle_seconds: float) -> None:
        now = time.monotonic()
        for room_id, room in list(self.rooms.items()):
            if not room.clients and now - room.left_at >= idle_seconds:
                room.task.cancel()
                del self.rooms[room_id]

    async def watch_weather(self) -> None:
        """Fetch live rain every ten minutes."""
        async with httpx2.AsyncClient() as client:
            while True:
                wait = WEATHER_SECONDS
                try:
                    self.live, self.live_failed = await fetch_live(client), False
                except WeatherError as error:
                    log.warning("live weather failed: %s", error)
                    self.live_failed, wait = True, WEATHER_RETRY_SECONDS
                for room in list(self.rooms.values()):
                    try:
                        room.live_rain()
                    except Exception:
                        log.exception("weather update failed")
                await asyncio.sleep(wait)
