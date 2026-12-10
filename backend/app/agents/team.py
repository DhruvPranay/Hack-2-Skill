"""The relief team: runs the agents in order and moves the simulation forward."""

from shapely.geometry import Polygon

from ..sos import SosReport
from ..trucks import Status, Truck
from ..weather import Reading, Storm, describe, time_text
from ..world import Approval, Flood, Order, Shelter, Sos, World
from .coordinator import Coordinator
from .needs import Needs
from .route import Route
from .sentinel import Sentinel
from .supply import Supply
from .wording import amount

STORM_HOUR_MINUTES = 5  # simulated minutes per hour of a replayed storm


class ReliefTeam:
    """Runs the agents in order and moves the simulation forward."""

    def __init__(self, world: World):
        self.world = world
        self.storm: Storm | None = None
        self.storm_minutes = 0.0
        self.sentinel = Sentinel()
        self.needs = Needs()
        self.supply = Supply()
        self.route = Route()
        self.coordinator = Coordinator(self.supply, self.route)

    def add_flood(self, ring: list[list[float]], area: Polygon, name: str | None = None) -> Flood:
        flood = self.sentinel.flood(self.world, ring, area, name)
        self._respond()
        return flood

    def clear_flood(self, flood: Flood) -> None:
        self.sentinel.clear(self.world, flood)
        self._respond()

    # -- weather -----------------------------------------------------------

    def rain(self, reading: Reading) -> None:
        """Act on a new reading, live or replayed."""
        worst = max(reading.total.values())
        self.world.weather = {
            "storm": self.storm.name if self.storm else None,
            "at": time_text(reading.at, with_date=self.storm is not None),
            "now": round(max(reading.now.values()), 1),
            "total": round(worst),
            "word": describe(worst),
            "problem": None,
        }
        if self.sentinel.rain(self.world, reading):
            self.route.recheck(self.world)
            self.coordinator.step(self.world)

    def rain_unavailable(self) -> None:
        """Keep the last reading on screen, marked as out of date."""
        last = self.world.weather or {
            "storm": None, "at": None, "now": None, "total": None, "word": None,
        }
        self.world.weather = {**last, "problem": "Live weather can't be reached."}
        self.world.touch()

    def play_storm(self, storm: Storm | None) -> None:
        """Start a replay, or stop one with None. Roads already closed stay closed."""
        self.storm, self.storm_minutes = storm, 0.0
        self.world.weather = None
        self.sentinel.forget_rain(self.world)
        if storm:
            self.world.say("Sentinel", f"Replaying the rain from {storm.name}.")
            self.rain(storm.reading(storm.first))
        else:
            self.world.say("Sentinel", "Back to live weather.")
            self.route.recheck(self.world)

    def _play_on(self, minutes: float) -> None:
        hour = int(self.storm_minutes // STORM_HOUR_MINUTES)
        self.storm_minutes += minutes
        now = int(self.storm_minutes // STORM_HOUR_MINUTES)
        if now != hour and self.storm.first + now <= self.storm.last:
            self.rain(self.storm.reading(self.storm.first + now))

    def decide(self, approval: Approval, approved: bool) -> None:
        if approval.kind != "close_area":
            self.coordinator.decide(self.world, approval, approved)
            return
        self.world.approvals.pop(approval.id)
        self.world.say("You", approval.approve if approved else approval.decline, "action")
        risk = self.world.risks[approval.ref]
        if approved:
            self.add_flood(risk.ring, risk.area, risk.name)
        else:
            self.sentinel.kept_open.add(risk.id)

    def _respond(self) -> None:
        self.route.recheck(self.world)
        self.coordinator.floods_changed()
        self.coordinator.step(self.world)

    def advance(self, minutes: float) -> None:
        world = self.world
        world.clock += minutes
        if self.storm:
            self._play_on(minutes)
        for shelter in world.shelters.values():
            for item in shelter.cover:
                shelter.cover[item] = max(0.0, shelter.cover[item] - minutes / 60)

        freed = False
        for truck in world.trucks.values():
            if truck.moving and truck.drive(minutes):
                freed |= self._arrive(truck)
        for order in world.orders.values():
            if order.status == "by_boat" and world.clock >= order.due:
                self._deliver(order, "The boat")

        if self.needs.step(world) or freed:
            self.coordinator.step(world)

    def _arrive(self, truck: Truck) -> bool:
        """Returns True when a truck is back at its depot, ready for work."""
        if truck.order_id:
            self._deliver(self.world.orders[truck.order_id], truck.id)
            truck.cargo = None
            self.route.send_home(self.world, truck)
            return False
        self.supply.unload(self.world, truck)
        truck.status = Status.IDLE
        truck.abandoned = []
        self.world.touch()
        return True

    def _deliver(self, order: Order, carrier: str) -> None:
        shelter = self.world.shelters[order.shelter]
        order.status, order.arrived = "delivered", self.world.clock
        if order.sos:
            # Extra people, so the shelter's own supplies are left as they were.
            self._deliver_sos(order, shelter, carrier)
            return
        shelter.cover[order.item] += order.qty / shelter.use_per_hour(order.item)
        self.world.say(
            "Coordinator",
            f"{carrier} delivered {amount(order.qty, order.item)} to {shelter.name}. "
            f"It now has {shelter.cover[order.item]:.0f} h.",
            "action",
            order.truck,
        )

    def _deliver_sos(self, order: Order, shelter: Shelter, carrier: str) -> None:
        sos = self.world.sos[order.sos]
        left = [o for o in self.world.orders.values() if o.sos == sos.id and o.status != "delivered"]
        if not left:
            sos.status = "helped"
        self.world.say(
            "Coordinator",
            f"{carrier} brought {amount(order.qty, order.item)} to {shelter.name} "
            f"for the {sos.people:,} people who sent an SOS."
            + ("" if left else " That SOS is now closed."),
            "action",
            order.truck,
        )

    # -- SOS messages ------------------------------------------------------

    def sos_understood(self, sos: Sos, report: SosReport) -> None:
        self.needs.understand(self.world, sos, report)
        self.coordinator.step(self.world)

    def sos_reviewed(
        self, sos: Sos, shelter: str, people: int, items: list[str], critical: bool
    ) -> None:
        """A person filled in what the message left out."""
        sos.shelter, sos.people, sos.items = shelter, people, list(dict.fromkeys(items))
        if critical:
            sos.urgency = "critical"
        elif sos.urgency == "critical":
            sos.urgency = "high"
        self.world.say("You", "Checked an SOS and approved sending help.", "action")
        self.needs.send_help(self.world, sos)
        self.coordinator.step(self.world)

    def sos_dismissed(self, sos: Sos) -> None:
        sos.status, sos.reason = "dismissed", ""
        self.world.say("You", "Dismissed an SOS message.", "action")
