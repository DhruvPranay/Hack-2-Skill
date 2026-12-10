"""Shared state every agent reads and writes, plus the simulation clock."""

import itertools
from collections import deque
from dataclasses import dataclass, field

from shapely.geometry import Polygon

from . import scenario
from .roads import RoadNetwork
from .trucks import Status, Truck

START_MINUTE = 6 * 60  # the demo opens at 06:00
MINUTES_PER_SECOND = 0.5  # simulated minutes per real second at 1x


@dataclass
class Supplier:
    id: str
    name: str
    lon: float
    lat: float
    node: int
    stock: dict[str, float]


@dataclass
class Shelter:
    id: str
    name: str
    lon: float
    lat: float
    node: int
    people: int
    cover: dict[str, float]  # hours of each item left

    def use_per_hour(self, item: str) -> float:
        return self.people * scenario.USE_PER_PERSON_HOUR[item]


@dataclass
class Flood:
    id: str
    name: str
    ring: list[list[float]]
    area: Polygon  # local metres
    roads_blocked: int = 0


@dataclass
class Risk:
    """Low ground where heavy rain makes a flood likely. Roads stay open."""

    id: str  # watch area id
    name: str
    ring: list[list[float]]
    area: Polygon  # local metres
    rain: float  # mm over 24 hours


@dataclass
class Order:
    id: str
    shelter: str
    item: str
    qty: int
    created: float
    status: str = "open"  # open | on_road | by_boat | delivered
    supplier: str | None = None
    truck: str | None = None
    due: float | None = None  # boat arrival time
    arrived: float | None = None
    sos: str | None = None  # set when the order answers an SOS message


@dataclass
class Sos:
    """One message from the public, from arrival to help delivered."""

    id: str
    text: str
    at: float
    status: str = "reading"  # reading | review | sending | helped | dismissed
    reason: str = ""  # why a person needs to look at it
    summary: str = ""
    language: str = ""
    shelter: str | None = None
    people: int | None = None
    items: list[str] = field(default_factory=list)
    vulnerable: list[str] = field(default_factory=list)
    urgency: str = "high"  # critical | high | normal
    rescue: bool = False


@dataclass
class Approval:
    id: str
    kind: str  # replace_truck | boat | close_area
    ref: str  # order, shelter or watch area id
    title: str
    detail: str
    approve: str
    decline: str


@dataclass
class World:
    roads: RoadNetwork
    clock: float = START_MINUTE
    speed: int = 1
    paused: bool = False
    suppliers: dict[str, Supplier] = field(default_factory=dict)
    shelters: dict[str, Shelter] = field(default_factory=dict)
    trucks: dict[str, Truck] = field(default_factory=dict)
    floods: dict[str, Flood] = field(default_factory=dict)
    risks: dict[str, Risk] = field(default_factory=dict)
    weather: dict | None = None  # latest reading, as the browser shows it
    orders: dict[str, Order] = field(default_factory=dict)
    approvals: dict[str, Approval] = field(default_factory=dict)
    sos: dict[str, Sos] = field(default_factory=dict)
    feed: deque = field(default_factory=lambda: deque(maxlen=150))
    version: int = 0

    def __post_init__(self):
        self._ids = itertools.count(1)
        number = itertools.count(1)
        for sid, name, lon, lat, stock, trucks in scenario.SUPPLIERS:
            node = self.roads.nearest_node(lon, lat)
            self.suppliers[sid] = Supplier(sid, name, lon, lat, node, dict(stock))
            for _ in range(trucks):
                tid = f"T{next(number)}"
                self.trucks[tid] = Truck(tid, sid, node, tuple(self.roads.node_xy[node]))
        for sid, name, lon, lat, people, cover in scenario.SHELTERS:
            node = self.roads.nearest_node(lon, lat)
            self.shelters[sid] = Shelter(sid, name, lon, lat, node, people, dict(cover))

    # -- helpers -----------------------------------------------------------

    def new_id(self, prefix: str) -> str:
        return f"{prefix}{next(self._ids)}"

    def touch(self) -> None:
        self.version += 1

    def say(self, agent: str, text: str, kind: str = "info", truck: str | None = None) -> None:
        """Post to the feed. kind: info | action | alert"""
        self.feed.appendleft(
            {"id": self.new_id("m"), "at": self.clock, "agent": agent,
             "kind": kind, "text": text, "truck": truck}
        )
        self.touch()

    @property
    def flood_areas(self) -> list[Polygon]:
        return [f.area for f in self.floods.values()]

    def refresh_floods(self) -> None:
        self.roads.set_floods(self.flood_areas, [r.area for r in self.risks.values()])
        self.touch()

    def reachable(self, start: int, goal: int) -> bool:
        return self.roads.route(start, goal) is not None

    # -- views for the browser ---------------------------------------------

    def tick_view(self) -> dict:
        """Small and frequent: the clock and where each truck is."""
        return {
            "type": "tick",
            "clock": round(self.clock, 2),
            "trucks": {
                t.id: {"at": self.roads.to_lonlat(*t.xy), "left": round(t.minutes_left(), 1)}
                for t in self.trucks.values()
            },
        }

    def state_view(self) -> dict:
        """Everything else, sent only when something changes."""
        return {
            "type": "state",
            "version": self.version,
            "clock": round(self.clock, 2),
            "speed": self.speed,
            "paused": self.paused,
            "bounds": self.roads.bounds,
            "units": scenario.UNIT,
            "places": [{"id": area_id, "name": name} for area_id, name, *_ in scenario.WATCH_AREAS],
            "suppliers": [
                {"id": s.id, "name": s.name, "at": [s.lon, s.lat],
                 "stock": {k: round(v) for k, v in s.stock.items()}}
                for s in self.suppliers.values()
            ],
            "shelters": [
                {"id": s.id, "name": s.name, "at": [s.lon, s.lat], "people": s.people,
                 "cover": {k: round(v, 1) for k, v in s.cover.items()}}
                for s in self.shelters.values()
            ],
            "trucks": [
                {"id": t.id, "depot": t.depot, "status": t.status.value, "order": t.order_id,
                 "at": self.roads.to_lonlat(*t.xy), "left": round(t.minutes_left(), 1),
                 "km": round(t.km_left(), 1), "reroutes": t.reroutes,
                 "path": t.path(self.roads) if t.status is not Status.IDLE else [],
                 "abandoned": t.abandoned}
                for t in self.trucks.values()
            ],
            "floods": [
                {"id": f.id, "name": f.name, "ring": f.ring, "roadsBlocked": f.roads_blocked}
                for f in self.floods.values()
            ],
            "risks": [
                {"id": r.id, "name": r.name, "ring": r.ring, "rain": round(r.rain)}
                for r in self.risks.values()
            ],
            "weather": self.weather,
            "blocked": self.blocked_lines(),
            "orders": [
                {"id": o.id, "shelter": o.shelter, "item": o.item, "qty": o.qty,
                 "status": o.status, "supplier": o.supplier, "truck": o.truck, "due": o.due,
                 "sos": o.sos}
                for o in self.orders.values() if o.status != "delivered"
            ],
            "delivered": sum(o.status == "delivered" for o in self.orders.values()),
            "approvals": [vars(a) for a in self.approvals.values()],
            "sos": [vars(s) for s in reversed(self.sos.values())][:20],
            "feed": list(self.feed)[:60],
        }

    def blocked_lines(self) -> list[list[list[float]]]:
        return [
            [self.roads.to_lonlat(x, y) for x, y in self.roads.edges[i].line.coords]
            for i in self.roads.blocked
        ]
