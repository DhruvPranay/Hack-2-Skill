"""HTTP + WebSocket server.

Run from the backend folder:  uvicorn app.main:app --port 8000
"""

import asyncio
import contextlib
import mimetypes
from pathlib import Path
from typing import Annotated, Literal

from fastapi import (
    Depends,
    FastAPI,
    Header,
    HTTPException,
    Request,
    WebSocket,
    WebSocketDisconnect,
)
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, ValidationError

from . import scenario
from .protection import Protection, same_site
from .rooms import DATA, Hub, NotAllowed, Room, TooSmall
from .world import Sos

# Windows can report script files as plain text, which browsers refuse to run.
mimetypes.add_type("text/javascript", ".js")
mimetypes.add_type("text/javascript", ".mjs")

DIST = Path(__file__).resolve().parents[2] / "frontend" / "dist"
HELLO_SECONDS = 10  # a new connection must say which room it wants within this time
BUSY, REFUSED = 1013, 1008  # WebSocket close codes


@contextlib.asynccontextmanager
async def lifespan(app: FastAPI):
    hub = app.state.hub = Hub()
    weather = asyncio.create_task(hub.watch_weather())
    yield
    weather.cancel()
    for room in hub.rooms.values():
        room.task.cancel()


app = FastAPI(
    title="Relief control room", lifespan=lifespan,
    docs_url=None, redoc_url=None, openapi_url=None,
)
app.add_middleware(GZipMiddleware, minimum_size=2000)
app.add_middleware(Protection)


@app.exception_handler(NotAllowed)
async def not_allowed(_request: Request, error: NotAllowed) -> JSONResponse:
    return JSONResponse({"detail": str(error)}, 409)


@app.exception_handler(RequestValidationError)
async def not_valid(_request: Request, _error: RequestValidationError) -> JSONResponse:
    """Never repeat what was sent: it may be huge, or not even valid JSON."""
    return JSONResponse({"detail": "Some of that isn't filled in correctly. Check it and try again."}, 422)


def find_room(request: Request, x_room: Annotated[str, Header(max_length=64)]) -> Room:
    room = request.app.state.hub.rooms.get(x_room)
    if room is None:
        raise HTTPException(409, "Still connecting. Try again in a moment.")
    if not room.spend_action():
        raise HTTPException(429, "Too many changes at once. Wait a moment and try again.")
    return room


MyRoom = Annotated[Room, Depends(find_room)]


# -- what the browser sends ------------------------------------------------

# Generous bounds around Chennai. They also turn away NaN and infinity.
Lon = Annotated[float, Field(ge=79.5, le=81)]
Lat = Annotated[float, Field(ge=12.5, le=13.5)]


class HelloIn(BaseModel):
    room: str = Field(pattern=r"^[\w-]{8,64}$")


class FloodIn(BaseModel):
    ring: list[tuple[Lon, Lat]] = Field(min_length=3, max_length=1000)


class DecisionIn(BaseModel):
    approved: bool


class SosIn(BaseModel):
    text: str = Field(max_length=1000)


class SosReviewIn(BaseModel):
    shelter: str
    people: int = Field(ge=1, le=20_000)
    items: list[Literal["water", "food", "medicine"]] = Field(min_length=1, max_length=3)
    critical: bool = False


class StormIn(BaseModel):
    on: bool


class ControlIn(BaseModel):
    paused: bool | None = None
    speed: Literal[1, 2, 4] | None = None


# -- fixed data ------------------------------------------------------------


@app.get("/api/health")
def health():
    return {"ok": True}


@app.get("/api/basemap")
def basemap():
    return FileResponse(DATA / "basemap.json", media_type="application/json")


@app.get("/api/comparison")
def comparison():
    return FileResponse(DATA / "comparison.json", media_type="application/json")


# -- floods ----------------------------------------------------------------


@app.post("/api/floods", status_code=201)
async def add_flood(body: FloodIn, room: MyRoom):
    room.check_flood_limit()
    try:
        area = room.polygon([list(p) for p in body.ring])
    except TooSmall as error:
        raise HTTPException(422, str(error)) from error
    # Show exactly the shape the agents are using, not the raw scribble.
    clean = [room.roads.to_lonlat(x, y) for x, y in area.exterior.coords]
    flood = room.team.add_flood(clean, area)
    return {"id": flood.id, "roadsBlocked": flood.roads_blocked}


@app.post("/api/floods/places/{place_id}", status_code=201)
async def flood_place(place_id: str, room: MyRoom):
    """Flood a known low-lying area, without having to draw it."""
    place = next((p for p in scenario.WATCH_AREAS if p[0] == place_id), None)
    if place is None:
        raise HTTPException(404, "That place isn't on the list.")
    _, name, _, ring = place
    if any(f.name == name for f in room.world.floods.values()):
        raise HTTPException(409, f"{name} is already flooded.")
    room.check_flood_limit()
    flood = room.team.add_flood(ring, room.polygon(ring), name)
    return {"id": flood.id, "roadsBlocked": flood.roads_blocked}


@app.delete("/api/floods/{flood_id}", status_code=204)
async def clear_flood(flood_id: str, room: MyRoom):
    flood = room.world.floods.get(flood_id)
    if flood is None:
        raise HTTPException(404, "That flood zone has already cleared.")
    room.team.clear_flood(flood)


# -- decisions and SOS messages --------------------------------------------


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


# -- running the simulation ------------------------------------------------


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
async def watch(socket: WebSocket):
    """Live updates. The first message names the room, so it stays out of server logs."""
    await socket.accept()
    if not same_site(socket.headers):
        await socket.close(REFUSED, "other site")
        return
    try:
        hello = HelloIn.model_validate_json(
            await asyncio.wait_for(socket.receive_text(), HELLO_SECONDS)
        )
    except (ValidationError, TimeoutError):
        await socket.close(REFUSED, "no room named")
        return
    except WebSocketDisconnect:
        return

    room = socket.app.state.hub.open_room(hello.room)
    if room is None or not room.join(socket):
        await socket.close(BUSY, "busy")
        return
    with contextlib.suppress(WebSocketDisconnect):
        try:
            await socket.send_json(room.world.state_view())
            while True:
                await socket.receive_text()
        finally:
            room.leave(socket)


if DIST.exists():
    app.mount("/", StaticFiles(directory=DIST, html=True), name="site")
