"""HTTP + WebSocket server.

Run from the backend folder:  uvicorn app.main:app --port 8000
"""

import asyncio
import contextlib
import logging
import mimetypes
import os
import time
from pathlib import Path
from typing import Annotated, Literal

import httpx2
from fastapi import Depends, FastAPI, Header, HTTPException, Query, WebSocket, WebSocketDisconnect
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from shapely import make_valid
from shapely.geometry import MultiPolygon, Polygon

from . import scenario
from .agents import ReliefTeam
from .roads import RoadNetwork
from .sos import CannotRead, SosReader
from .weather import Reading, Storm, WeatherError, fetch_live
from .world import MINUTES_PER_SECOND, Sos, World

# Windows can report script files as plain text, which browsers refuse to run.
mimetypes.add_type("text/javascript", ".js")
mimetypes.add_type("text/javascript", ".mjs")

log = logging.getLogger("relief")
BACKEND = Path(__file__).resolve().parents[1]
DATA = BACKEND / "data"
DIST = BACKEND.parent / "frontend" / "dist"

TICK_SECONDS = 0.1
MAX_STEP_SECONDS = 1  # a slow server catches up in steps no longer than this
MIN_FLOOD_M2 = 5_000
WEATHER_SECONDS = 600
WEATHER_RETRY_SECONDS = 60
# Limits that keep a small public server standing.
MAX_ROOMS = int(os.environ.get("MAX_ROOMS", "20"))
ROOM_IDLE_SECONDS = 600  # come back within this time and carry on where you were
MAX_FLOODS = 20
MAX_OPEN_SOS = 20


class Room:
    """One visitor's simulation. Nobody else's clicks can change it."""

    def __init__(self, hub: "Hub"):
        self.hub = hub
        self.roads = hub.roads.fork()
        self.clients: set[WebSocket] = set()
        self.left_at = time.monotonic()  # when the last browser went away
        self.reset()
        self.task = asyncio.create_task(self.run())

    def reset(self) -> None:
        self.roads.set_floods([])
        self.world = World(self.roads)
        self.team = ReliefTeam(self.world)
        name, ring = scenario.OPENING_FLOOD
        self.team.add_flood(ring, self.polygon(ring), name)
        self.live_rain()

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
            raise ValueError("That flood zone is too small. Draw a larger loop.")
        return area

    def check_flood_limit(self) -> None:
        if len(self.world.floods) >= MAX_FLOODS:
            raise HTTPException(409, "That's the most floods the map can hold. Clear one first.")

    # -- SOS messages ------------------------------------------------------

    def receive_sos(self, text: str) -> Sos:
        """File the message at once; Claude reads it while the trucks keep moving."""
        if sum(s.status in ("reading", "review") for s in self.world.sos.values()) >= MAX_OPEN_SOS:
            raise HTTPException(409, "Deal with the waiting messages first.")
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
                self.clients.discard(client)
                self.left_at = time.monotonic()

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


hub: Hub


@contextlib.asynccontextmanager
async def lifespan(_app: FastAPI):
    global hub
    hub = Hub()
    task = asyncio.create_task(hub.watch_weather())
    yield
    task.cancel()
    for room in hub.rooms.values():
        room.task.cancel()


app = FastAPI(title="Relief control room", lifespan=lifespan)
app.add_middleware(GZipMiddleware, minimum_size=2000)


def find_room(x_room: Annotated[str, Header()]) -> Room:
    room = hub.rooms.get(x_room)
    if room is None:
        raise HTTPException(409, "Still connecting. Try again in a moment.")
    return room


MyRoom = Annotated[Room, Depends(find_room)]


class FloodIn(BaseModel):
    ring: list[tuple[float, float]] = Field(min_length=3, max_length=1000)
    name: str | None = Field(default=None, max_length=60)


class DecisionIn(BaseModel):
    approved: bool


class SosIn(BaseModel):
    text: str = Field(max_length=1000)


class SosReviewIn(BaseModel):
    shelter: str
    people: int = Field(ge=1, le=20_000)
    items: list[Literal["water", "food", "medicine"]] = Field(min_length=1)
    critical: bool = False


class StormIn(BaseModel):
    on: bool


class ControlIn(BaseModel):
    paused: bool | None = None
    speed: Literal[1, 2, 4] | None = None


@app.get("/api/health")
def health():
    return {"ok": True}

@app.get("/api/basemap")
def basemap():
    return FileResponse(DATA / "basemap.json", media_type="application/json")


@app.get("/api/comparison")
def comparison():
    return FileResponse(DATA / "comparison.json", media_type="application/json")


@app.post("/api/floods", status_code=201)
async def add_flood(body: FloodIn, room: MyRoom):
    room.check_flood_limit()
    ring = [list(p) for p in body.ring]
    try:
        area = room.polygon(ring)
    except ValueError as error:
        raise HTTPException(422, str(error))
    # Show exactly the shape the agents are using, not the raw scribble.
    clean = [room.roads.to_lonlat(x, y) for x, y in area.exterior.coords]
    flood = room.team.add_flood(clean, area, body.name)
    return {"id": flood.id, "roadsBlocked": flood.roads_blocked}


@app.post("/api/floods/adyar", status_code=201)
async def add_adyar(room: MyRoom):
    name, ring = scenario.ADYAR_FLOOD
    room.check_flood_limit()
    if any(f.name == name for f in room.world.floods.values()):
        raise HTTPException(409, "The Adyar flood is already on the map.")
    flood = room.team.add_flood(ring, room.polygon(ring), name)
    return {"id": flood.id, "roadsBlocked": flood.roads_blocked}


@app.delete("/api/floods/{flood_id}", status_code=204)
async def clear_flood(flood_id: str, room: MyRoom):
    flood = room.world.floods.get(flood_id)
    if flood is None:
        raise HTTPException(404, "That flood zone has already cleared.")
    room.team.clear_flood(flood)


@app.post("/api/approvals/{approval_id}", status_code=204)
async def decide(approval_id: str, body: DecisionIn, room: MyRoom):
    approval = room.world.approvals.get(approval_id)
    if approval is None:
        raise HTTPException(404, "That decision is no longer needed.")
    room.team.decide(approval, body.approved)


def sos_to_review(room: Room, sos_id: str) -> Sos:
    sos = room.world.sos.get(sos_id)
    if sos is None or sos.status != "review":
        raise HTTPException(409, "That message has already been dealt with.")
    return sos


@app.post("/api/sos", status_code=202)
async def receive_sos(body: SosIn, room: MyRoom):
    text = body.text.strip()
    if not text:
        raise HTTPException(422, "Type or paste a message first.")
    return {"id": room.receive_sos(text).id}


@app.post("/api/sos/{sos_id}/send", status_code=204)
async def send_sos_help(sos_id: str, body: SosReviewIn, room: MyRoom):
    sos = sos_to_review(room, sos_id)
    if body.shelter not in room.world.shelters:
        raise HTTPException(422, "Choose the nearest shelter.")
    room.team.sos_reviewed(sos, body.shelter, body.people, body.items, body.critical)


@app.post("/api/sos/{sos_id}/dismiss", status_code=204)
async def dismiss_sos(sos_id: str, room: MyRoom):
    room.team.sos_dismissed(sos_to_review(room, sos_id))


@app.post("/api/control", status_code=204)
async def control(body: ControlIn, room: MyRoom):
    if body.paused is not None:
        room.world.paused = body.paused
    if body.speed is not None:
        room.world.speed = body.speed
    room.world.touch()


@app.post("/api/storm", status_code=204)
async def play_storm(body: StormIn, room: MyRoom):
    room.play_storm(body.on)


@app.post("/api/reset", status_code=204)
async def reset(room: MyRoom):
    room.reset()


@app.websocket("/ws")
async def watch(socket: WebSocket, room: Annotated[str, Query(pattern=r"^[\w-]{8,64}$")]):
    await socket.accept()
    mine = hub.open_room(room)
    if mine is None:
        await socket.close(1013, "busy")
        return
    mine.clients.add(socket)
    try:
        await socket.send_json(mine.world.state_view())
        while True:
            await socket.receive_text()
    except WebSocketDisconnect:
        pass
    finally:
        mine.clients.discard(socket)
        mine.left_at = time.monotonic()

if DIST.exists():
    app.mount("/", StaticFiles(directory=DIST, html=True), name="site")
