"""Road network: loading, flood blocking, and safe-route search.

Routes always come from a shortest-path algorithm over real roads. No agent,
rule-based or LLM, is allowed to invent one.
"""

import copy
import itertools
import json
import math
from dataclasses import dataclass
from pathlib import Path

import networkx as nx
import numpy as np
from shapely.geometry import LineString, Polygon
from shapely.strtree import STRtree

from .scenario import RAIN_SPEED

# Roads this close to a flood stay open but cost more, so trucks keep clear.
CAUTION_METRES = 250
CAUTION_PENALTY = 2.5


@dataclass(frozen=True)
class Edge:
    id: int
    u: int
    v: int
    name: str
    kind: str
    speed_kmh: float
    line: LineString  # in local metres

    @property
    def length(self) -> float:
        return self.line.length

    @property
    def minutes(self) -> float:
        return self.length / 1000 / self.speed_kmh * 60


class RoadNetwork:
    def __init__(self, path: Path):
        raw = json.loads(path.read_text("utf-8"))
        self.bounds = raw["bounds"]
        west, south, _east, north = self.bounds
        self._lon0, self._lat0 = west, south
        self._kx = 111_320 * math.cos(math.radians((south + north) / 2))
        self._ky = 110_574

        self.node_xy = np.array([self.to_xy(lon, lat) for lon, lat in raw["nodes"]])
        self.edges: list[Edge] = []
        self.graph = nx.DiGraph()
        for e in raw["edges"]:
            if e["u"] == e["v"]:
                continue
            line = LineString([self.to_xy(lon, lat) for lon, lat in e["coords"]])
            speed = e["speed"] * RAIN_SPEED
            edge = Edge(len(self.edges), e["u"], e["v"], e["name"], e["kind"], speed, line)
            # Parallel roads between the same junctions: keep both in `edges`
            # (both can flood) and let the search pick the best open one.
            self.edges.append(edge)
            if self.graph.has_edge(edge.u, edge.v):
                self.graph[edge.u][edge.v]["options"].append(edge)
            else:
                self.graph.add_edge(edge.u, edge.v, options=[edge])

        self._tree = STRtree([e.line for e in self.edges])
        self.blocked: frozenset[int] = frozenset()
        self.caution: frozenset[int] = frozenset()

    def fork(self) -> "RoadNetwork":
        """The same roads with their own closures, for a separate simulation."""
        return copy.copy(self)

    # -- coordinates -------------------------------------------------------

    def to_xy(self, lon: float, lat: float) -> tuple[float, float]:
        return ((lon - self._lon0) * self._kx, (lat - self._lat0) * self._ky)

    def to_lonlat(self, x: float, y: float) -> list[float]:
        return [round(x / self._kx + self._lon0, 6), round(y / self._ky + self._lat0, 6)]

    def nearest_node(self, lon: float, lat: float) -> int:
        delta = self.node_xy - np.array(self.to_xy(lon, lat))
        return int(np.argmin((delta**2).sum(axis=1)))

    # -- floods ------------------------------------------------------------

    def edges_touching(self, area: Polygon) -> set[int]:
        return {int(i) for i in self._tree.query(area, predicate="intersects")}

    def set_floods(self, areas: list[Polygon], risky: list[Polygon] = ()) -> None:
        """Close flooded roads, and steer trucks away from risky ones."""
        blocked: set[int] = set()
        near: set[int] = set()
        for area in areas:
            blocked |= self.edges_touching(area)
            near |= self.edges_touching(area.buffer(CAUTION_METRES))
        for area in risky:
            near |= self.edges_touching(area)
        self.blocked = frozenset(blocked)
        self.caution = frozenset(near - blocked)

    # -- search ------------------------------------------------------------

    def penalty(self, edge: Edge) -> float:
        """How much worse than its driving time a road is, being near water."""
        return CAUTION_PENALTY if edge.id in self.caution or edge.id in self.blocked else 1

    def _cost(self, edge: Edge) -> float | None:
        if edge.id in self.blocked:
            return None
        return edge.minutes * (CAUTION_PENALTY if edge.id in self.caution else 1)

    def _best(self, options: list[Edge]) -> tuple[float, Edge] | None:
        open_ = [(c, e) for e in options if (c := self._cost(e)) is not None]
        return min(open_, key=lambda item: item[0]) if open_ else None

    def _weight(self, _u, _v, data) -> float | None:
        best = self._best(data["options"])
        return best[0] if best else None  # None hides the road from networkx

    def route(self, start: int, goal: int) -> list[Edge] | None:
        """Safest quick route, or None when floods cut the goal off."""
        if start == goal:
            return []
        try:
            _, nodes = nx.bidirectional_dijkstra(self.graph, start, goal, weight=self._weight)
        except nx.NetworkXNoPath:
            return None
        return [
            self._best(self.graph[u][v]["options"])[1]
            for u, v in itertools.pairwise(nodes)
        ]


def minutes_of(edges: list[Edge]) -> float:
    return sum(e.minutes for e in edges)


def km_of(edges: list[Edge]) -> float:
    return sum(e.length for e in edges) / 1000
