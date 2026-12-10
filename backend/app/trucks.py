"""Truck movement along road edges."""

from dataclasses import dataclass, field
from enum import StrEnum

from shapely.geometry import LineString, Point
from shapely.ops import substring

from .roads import Edge, RoadNetwork


class Status(StrEnum):
    IDLE = "idle"            # parked at its depot
    DELIVERING = "delivering"
    RETURNING = "returning"
    WAITING = "waiting"      # on dry road, but every way on is flooded
    CAUGHT = "caught"        # inside a flood zone


@dataclass
class Leg:
    """One road edge being driven, possibly backwards after a U-turn."""

    edge: Edge
    line: LineString
    start: int
    end: int

    @classmethod
    def along(cls, edge: Edge) -> "Leg":
        return cls(edge, edge.line, edge.u, edge.v)

    def turned(self) -> "Leg":
        # Emergency vehicles may turn round, even on a divided road.
        return Leg(self.edge, LineString(list(self.line.coords)[::-1]), self.end, self.start)


@dataclass
class Truck:
    id: str
    depot: str            # supplier id
    node: int             # last junction reached
    xy: tuple[float, float]
    status: Status = Status.IDLE
    legs: list[Leg] = field(default_factory=list)
    metres: float = 0.0   # distance driven along legs[0]
    order_id: str | None = None
    goal: int | None = None
    cargo: tuple[str, int] | None = None  # item, quantity on board
    abandoned: list[list[float]] = field(default_factory=list)  # old route, for the map
    reroutes: int = 0

    @property
    def moving(self) -> bool:
        return self.status in (Status.DELIVERING, Status.RETURNING)

    def drive(self, minutes: float) -> bool:
        """Advance along the route. Returns True on arrival."""
        while self.legs:
            leg = self.legs[0]
            speed = leg.edge.speed_kmh * 1000 / 60  # metres per minute
            left = leg.line.length - self.metres
            if minutes * speed < left:
                self.metres += minutes * speed
                point = leg.line.interpolate(self.metres)
                self.xy = (point.x, point.y)
                return False
            minutes -= left / speed
            self.legs.pop(0)
            self.metres = 0.0
            self.node = leg.end
            self.xy = leg.line.coords[-1]
        return True

    def remaining_lines(self) -> list[LineString]:
        """Geometry still ahead of the truck."""
        lines = []
        for i, leg in enumerate(self.legs):
            line = substring(leg.line, self.metres, leg.line.length) if i == 0 else leg.line
            if line.geom_type == "LineString" and line.length > 0:
                lines.append(line)
        return lines

    def minutes_left(self) -> float:
        total = sum(leg.line.length / 1000 / leg.edge.speed_kmh * 60 for leg in self.legs)
        if self.legs:
            total -= self.metres / 1000 / self.legs[0].edge.speed_kmh * 60
        return total

    def cost_left(self, roads: RoadNetwork) -> float:
        """Minutes left, counting roads near water as longer than they are."""
        total = sum(leg.edge.minutes * roads.penalty(leg.edge) for leg in self.legs)
        if self.legs:
            edge = self.legs[0].edge
            total -= self.metres / 1000 / edge.speed_kmh * 60 * roads.penalty(edge)
        return total

    def km_left(self) -> float:
        return (sum(leg.line.length for leg in self.legs) - self.metres) / 1000

    def path(self, roads: RoadNetwork) -> list[list[float]]:
        points: list[list[float]] = []
        for line in self.remaining_lines():
            for x, y in line.coords:
                p = roads.to_lonlat(x, y)
                if not points or points[-1] != p:
                    points.append(p)
        return points

    def in_flood(self, floods) -> bool:
        point = Point(self.xy)
        return any(area.intersects(point) for area in floods)

    def route_hits(self, floods, within: float = float("inf")) -> bool:
        """Does the road ahead meet a flood, within this many metres?"""
        for line in self.remaining_lines():
            near = line if line.length <= within else substring(line, 0, within)
            if any(a.intersects(near) for a in floods):
                return True
            within -= line.length
            if within <= 0:
                break
        return False

    def plan(self, roads: RoadNetwork, goal: int, floods) -> list[Leg] | None:
        """Best safe route from the truck's exact position, mid-road included.

        Mid-road there are two choices: carry on to the next junction or turn
        back to the last one. Both are tried, and the quicker safe one wins.
        Returns None when neither works. The first leg keeps the truck's place.
        """
        if not self.legs:
            edges = roads.route(self.node, goal)
            return None if edges is None else [Leg.along(e) for e in edges]

        here = self.legs[0]
        best: tuple[float, list[Leg]] | None = None
        for leg, done in ((here, self.metres), (here.turned(), here.line.length - self.metres)):
            ahead = substring(leg.line, done, leg.line.length)
            if any(a.intersects(ahead) for a in floods):
                continue
            edges = roads.route(leg.end, goal)
            if edges is None:
                continue
            minutes = ahead.length / 1000 / leg.edge.speed_kmh * 60 + sum(e.minutes for e in edges)
            if best is None or minutes < best[0]:
                best = (minutes, [leg, *(Leg.along(e) for e in edges)])
        return best[1] if best else None

    def follow(self, legs: list[Leg], goal: int) -> None:
        """Switch to a plan made by `plan` without jumping position."""
        if self.legs and legs:
            turned = legs[0].line is not self.legs[0].line
            if turned:
                self.metres = self.legs[0].line.length - self.metres
        else:
            self.metres = 0.0
        self.legs = legs
        self.goal = goal
