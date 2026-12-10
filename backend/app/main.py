"""HTTP + WebSocket server.

Run from the backend folder:  uvicorn app.main:app --port 8000
"""

import asyncio
import contextlib
import logging
import mimetypes
from pathlib import Path
from typing import Literal

import httpx2
from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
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
MIN_FLOOD_M2 = 5_000
WEATHER_SECONDS = 600
WEATHER_RETRY_SECONDS = 60


class Hub:
    """Owns the running simulation and the browsers watching it."""

    def __init__(self):
        self.roads = RoadNetwork(DATA / "roads.json")
        self.clients: set[WebSocket] = set()
        self.reader = SosReader()
        self.storm = Storm(DATA / "storm.json")
        self.live: Reading | None = None
        self.jobs: set[asyncio.Task] = set()
        self.reset()

    def reset(self) -> None:
        self.roads.set_floods([])
        self.world = World(self.roads)
        self.team = ReliefTeam(self.world)
        name, ring = scenario.OPENING_FLOOD
        self.team.add_flood(ring, self.polygon(ring), name)
        if self.live:
            self.team.rain(self.live)

    def play_storm(self, on: bool) -> None:
        if on:
            self.team.play_storm(self.storm)
        elif self.team.storm:
            self.team.play_storm(None)
            if self.live:
                self.team.rain(self.live)

    async def watch_weather(self) -> None:
        """Fetch live rain every ten minutes. A replay carries on undisturbed."""
        async with httpx2.AsyncClient() as client:
            while True:
                wait = WEATHER_SECONDS
                try:
                    self.live = await fetch_live(client)
                    if not self.team.storm:
                        self.team.rain(self.live)
                except WeatherError as error:
                    log.warning("live weather failed: %s", error)
                    wait = WEATHER_RETRY_SECONDS
                    if not self.team.storm:
                        self.team.rain_unavailable()
                except Exception:
                    log.exception("weather update failed")
                await asyncio.sleep(wait)

    def polygon(self, ring: list[list[float]]) -> Polygon:
        """Hand-drawn loops can cross themselves; keep the largest clean piece."""
        shape = make_valid(Polygon([self.roads.to_xy(lon, lat) for lon, lat in ring]))
        parts = [g for g in getattr(shape, "geoms", [shape]) if isinstance(g, (Polygon, MultiPolygon))]
        flat = [p for g in parts for p in getattr(g, "geoms", [g])]
        area = max(flat, key=lambda p: p.area, default=Polygon())
        if area.area < MIN_FLOOD_M2:
            raise ValueError("That flood zone is too small. Draw a larger loop.")
        return area

    def receive_sos(self, text: str) -> Sos:
        """File the message at once; Claude reads it while the trucks keep moving."""
        sos = self.team.needs.receive(self.world, text)
        job = asyncio.create_task(self._read_sos(self.team, sos))
        self.jobs.add(job)
        job.add_done_callback(self.jobs.discard)
        return sos

    async def _read_sos(self, team: ReliefTeam, sos: Sos) -> None:
        # `team` is kept so a reply that lands after Restart can't touch the new run.
        try:
            team.sos_understood(sos, await self.reader.read(sos.text))
        except CannotRead as error:
            team.needs.cannot_read(team.world, sos, str(error))
        except Exception:
            # Whatever went wrong, a person must still see the message.
            log.exception("reading an SOS failed")
            team.needs.cannot_read(team.world, sos, "Something went wrong while reading this.")

    async def send_all(self, message: dict) -> None:
        for client in list(self.clients):
            try:
                await asyncio.wait_for(client.send_json(message), timeout=2)
            except Exception:
                self.clients.discard(client)

    async def run(self) -> None:
        sent_version, since_state = None, 0.0
        while True:
            started = asyncio.get_running_loop().time()
            try:
                if not self.world.paused:
                    self.team.advance(TICK_SECONDS * MINUTES_PER_SECOND * self.world.speed)
                since_state += TICK_SECONDS
                key = (id(self.world), self.world.version)
                if key != sent_version or since_state >= 1:
                    sent_version, since_state = key, 0.0
                    await self.send_all(self.world.state_view())
                else:
                    await self.send_all(self.world.tick_view())
            except Exception:
                log.exception("simulation step failed")
            spent = asyncio.get_running_loop().time() - started
            await asyncio.sleep(max(0.01, TICK_SECONDS - spent))


hub: Hub


@contextlib.asynccontextmanager
async def lifespan(_app: FastAPI):
    global hub
    hub = Hub()
    tasks = [asyncio.create_task(hub.run()), asyncio.create_task(hub.watch_weather())]
    yield
    for task in tasks:
        task.cancel()


app = FastAPI(title="Relief control room", lifespan=lifespan)
app.add_middleware(GZipMiddleware, minimum_size=2000)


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


@app.get("/api/basemap")
def basemap():
    return FileResponse(DATA / "basemap.json", media_type="application/json")


@app.get("/api/comparison")
def comparison():
    return FileResponse(DATA / "comparison.json", media_type="application/json")


@app.post("/api/floods", status_code=201)
async def add_flood(body: FloodIn):
    ring = [list(p) for p in body.ring]
    try:
        area = hub.polygon(ring)
    except ValueError as error:
        raise HTTPException(422, str(error))
    # Show exactly the shape the agents are using, not the raw scribble.
    clean = [hub.roads.to_lonlat(x, y) for x, y in area.exterior.coords]
    flood = hub.team.add_flood(clean, area, body.name)
    return {"id": flood.id, "roadsBlocked": flood.roads_blocked}


@app.post("/api/floods/adyar", status_code=201)
async def add_adyar():
    name, ring = scenario.ADYAR_FLOOD
    if any(f.name == name for f in hub.world.floods.values()):
        raise HTTPException(409, "The Adyar flood is already on the map.")
    flood = hub.team.add_flood(ring, hub.polygon(ring), name)
    return {"id": flood.id, "roadsBlocked": flood.roads_blocked}


@app.delete("/api/floods/{flood_id}", status_code=204)
async def clear_flood(flood_id: str):
    flood = hub.world.floods.get(flood_id)
    if flood is None:
        raise HTTPException(404, "That flood zone has already cleared.")
    hub.team.clear_flood(flood)


@app.post("/api/approvals/{approval_id}", status_code=204)
async def decide(approval_id: str, body: DecisionIn):
    approval = hub.world.approvals.get(approval_id)
    if approval is None:
        raise HTTPException(404, "That decision is no longer needed.")
    hub.team.decide(approval, body.approved)


def sos_to_review(sos_id: str) -> Sos:
    sos = hub.world.sos.get(sos_id)
    if sos is None or sos.status != "review":
        raise HTTPException(409, "That message has already been dealt with.")
    return sos


@app.post("/api/sos", status_code=202)
async def receive_sos(body: SosIn):
    text = body.text.strip()
    if not text:
        raise HTTPException(422, "Type or paste a message first.")
    return {"id": hub.receive_sos(text).id}


@app.post("/api/sos/{sos_id}/send", status_code=204)
async def send_sos_help(sos_id: str, body: SosReviewIn):
    sos = sos_to_review(sos_id)
    if body.shelter not in hub.world.shelters:
        raise HTTPException(422, "Choose the nearest shelter.")
    hub.team.sos_reviewed(sos, body.shelter, body.people, body.items, body.critical)


@app.post("/api/sos/{sos_id}/dismiss", status_code=204)
async def dismiss_sos(sos_id: str):
    hub.team.sos_dismissed(sos_to_review(sos_id))


@app.post("/api/control", status_code=204)
async def control(body: ControlIn):
    if body.paused is not None:
        hub.world.paused = body.paused
    if body.speed is not None:
        hub.world.speed = body.speed
    hub.world.touch()


@app.post("/api/storm", status_code=204)
async def play_storm(body: StormIn):
    hub.play_storm(body.on)


@app.post("/api/reset", status_code=204)
async def reset():
    hub.reset()


@app.websocket("/ws")
async def watch(socket: WebSocket):
    await socket.accept()
    await socket.send_json(hub.world.state_view())
    hub.clients.add(socket)
    try:
        while True:
            await socket.receive_text()
    except WebSocketDisconnect:
        pass
    finally:
        hub.clients.discard(socket)


if DIST.exists():
    app.mount("/", StaticFiles(directory=DIST, html=True), name="site")
