"""The same storm under three ways of working, to see what the agents add.

All three get the same trucks, stock, shelters, ordering rules and water, and the
storm runs at its real speed. Water covers a low-lying area at the moment its rain
limit is reached, and stays. A truck already inside is stuck. Any other driver
stops at the water's edge and reports it, which closes those roads for that side.

fixed    One route from each depot to each shelter, chosen before the storm. Once
         water is reported, every planned route through it is crossed off and
         trucks on one turn back. Nobody works out new routes.
own_way  The same plan, but drivers take the best way round once water is reported.
agents   The full team. It watches the rain, and a person answers its questions.

scripts/build_comparison.py runs this many times and saves the result.
"""

from typing import Literal

from shapely.geometry import Polygon

from .agents import ReliefTeam, Route
from .roads import Edge, RoadNetwork
from .scenario import OPENING_FLOOD, WATCH_AREAS
from .trucks import Status, Truck
from .weather import Storm
from .world import World

STEP = 0.2  # minutes
LOOK_AHEAD = 200  # metres; further than any truck drives in one step
ANSWER_MINUTES = 5  # how long a person takes over each question

Plan = Literal["fixed", "own_way", "agents"]


class PlannedRoads(RoadNetwork):
    """Depot-to-shelter routes are settled once. Drivers find their own way home."""

    def __init__(self, roads: RoadNetwork, depots: set[int], shelters: set[int], flexible: bool):
        self.__dict__.update(roads.__dict__)  # same roads, separate closures
        self.flexible = flexible
        self.planned = {(d, s): roads.route(d, s) for d in depots for s in shelters}

    def route(self, start: int, goal: int) -> list[Edge] | None:
        if (start, goal) not in self.planned:
            return super().route(start, goal)
        edges = self.planned[start, goal]
        if edges is None or any(e.id in self.blocked for e in edges):
            return super().route(start, goal) if self.flexible else None
        return edges


class PlannedRoute(Route):
    """Keeps to the plan. Unless flexible, a delivery that meets water turns back."""

    def __init__(self, team: ReliefTeam, flexible: bool):
        self.team, self.flexible = team, flexible

    def _reroute(self, world: World, truck: Truck) -> None:
        if truck.order_id and not self.flexible:
            self.team.coordinator._release_truck(world, world.orders[truck.order_id])
        else:
            super()._reroute(world, truck)

    def _find_better(self, world: World, truck: Truck) -> None:
        pass


class Trial:
    """One run of the storm, with its own copy of the city."""

    def __init__(self, roads: RoadNetwork, storm: Storm, plan: Plan, shift: int = 0):
        """`shift` moves the start, in storm hours, against the rain."""
        self.storm, self.plan = storm, plan
        self.first = storm.first + shift
        self.hours = storm.last - self.first
        self.water: dict[str, tuple[list, Polygon]] = {}  # name -> outline, area
        self.asked: dict[str, float] = {}
        self.without = 0.0  # person-hours with something run out
        self.ran_out: set[str] = set()
        self.stranded: set[str] = set()

        own = roads.fork()
        own.set_floods([self._area(own, OPENING_FLOOD[1])])
        self.world = World(own)
        if plan != "agents":
            self.world.roads = PlannedRoads(
                own,
                {s.node for s in self.world.suppliers.values()},
                {s.node for s in self.world.shelters.values()},
                flexible=plan == "own_way",
            )
        self.team = ReliefTeam(self.world)
        if plan != "agents":
            self.team.route = PlannedRoute(self.team, flexible=plan == "own_way")
            self.team.coordinator.route = self.team.route
        self._report(*OPENING_FLOOD)

    @staticmethod
    def _area(roads: RoadNetwork, ring: list) -> Polygon:
        return Polygon([roads.to_xy(lon, lat) for lon, lat in ring])

    def _report(self, name: str, ring: list) -> None:
        self.team.add_flood(ring, self._area(self.world.roads, ring), name)

    # -- one step ----------------------------------------------------------

    def _rain(self, hour: int) -> None:
        reading = self.storm.reading(self.first + hour)
        for area_id, name, limit, ring in WATCH_AREAS:
            if reading.total[area_id] >= limit and name not in self.water:
                self.water[name] = ring, self._area(self.world.roads, ring)
        if self.plan == "agents":
            self.team.rain(reading)

    def _meet_water(self) -> None:
        """A driver caught by water, or stopping at its edge, reports it."""
        known = {f.name for f in self.world.floods.values()}
        for name, (ring, area) in self.water.items():
            if name in known:
                continue
            if any(
                t.in_flood([area]) or (t.moving and t.route_hits([area], LOOK_AHEAD))
                for t in self.world.trucks.values() if t.status is not Status.IDLE
            ):
                self._report(name, ring)

    def _answer(self) -> None:
        for approval in list(self.world.approvals.values()):
            first = self.asked.setdefault(approval.id, self.world.clock)
            if self.world.clock - first >= ANSWER_MINUTES and approval.id in self.world.approvals:
                # No boats for anyone: this is about keeping the roads working.
                self.team.decide(approval, approval.kind != "boat")

    def _measure(self) -> None:
        for shelter in self.world.shelters.values():
            if min(shelter.cover.values()) <= 0:
                self.ran_out.add(shelter.id)
                self.without += shelter.people * STEP / 60
        self.stranded |= {
            t.id for t in self.world.trucks.values() if t.status in (Status.CAUGHT, Status.WAITING)
        }

    def step(self, count: int) -> None:
        per_hour = round(60 / STEP)
        if count % per_hour == 0:
            self._rain(count // per_hour)
        self._meet_water()
        self._answer()
        self.team.advance(STEP)
        self._measure()

    def run(self) -> dict:
        for count in range(round(self.hours * 60 / STEP)):
            self.step(count)
        return self.result()

    def result(self) -> dict:
        world = self.world
        orders = list(world.orders.values())
        done = [o for o in orders if o.arrived is not None]
        # An order that never arrives counts as waiting until the end.
        waits = [(world.clock if o.arrived is None else o.arrived) - o.created for o in orders]
        return {
            "deliveries": len(done),
            "undelivered": len(orders) - len(done),
            "wait": round(sum(waits) / len(waits)),
            "peopleOut": sum(world.shelters[s].people for s in self.ran_out),
            "sheltersOut": len(self.ran_out),
            "personHoursOut": round(self.without),
            "stranded": len(self.stranded),
        }
