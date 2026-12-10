"""The five agents. Each owns one kind of decision and reports it to the feed.

Claude reads the SOS messages (see sos.py). Everything here is plain rules, and
routes and quantities always come from ordinary algorithms.
"""

import math

from shapely.geometry import Polygon

from .roads import km_of, minutes_of
from .scenario import ITEM_NAME, USE_PER_PERSON_HOUR, WATCH_AREAS
from .sos import SosReport
from .trucks import Leg, Status, Truck
from .weather import HEAVY, Reading, Storm, describe, time_text
from .world import Approval, Flood, Order, Risk, Shelter, Sos, Supplier, World

REORDER_BELOW_HOURS = 6
TOP_UP_HOURS = 5
BOAT_MINUTES = 60
WORTH_SWITCHING_MINUTES = 3
STORM_HOUR_MINUTES = 5  # simulated minutes per hour of a replayed storm
SOS_HOURS = 12  # how long supplies sent to an SOS should last
SOS_AUTO_LIMIT = 500  # more people than this needs a person's OK
# Where an SOS sits in the queue, as if a shelter had this many hours left.
SOS_RANK = {"critical": -1, "high": 1, "normal": 4}


def amount(qty: float, item: str) -> str:
    if item == "water":
        return f"{qty:,.0f} L of water"
    return f"{qty:,.0f} {ITEM_NAME[item]}"


def mins(value: float) -> str:
    return f"{max(1, round(value))} min"


class Sentinel:
    """Watches for danger and marks it on the map."""

    def __init__(self):
        self.levels: dict[str, str] = {}  # watch area id -> ok | risk | flood
        self.kept_open: set[str] = set()  # areas a person chose not to close

    # -- rain --------------------------------------------------------------

    def rain(self, world: World, reading: Reading) -> bool:
        """Compare the rain with each low-lying area. True when risks changed."""
        flooded = {f.name for f in world.floods.values()}
        before = set(world.risks)
        for area_id, name, limit, ring in WATCH_AREAS:
            total = reading.total[area_id]
            level = "flood" if total >= limit else "risk" if total >= HEAVY else "ok"
            was, self.levels[area_id] = self.levels.get(area_id, "ok"), level
            if level != "flood":
                self.kept_open.discard(area_id)
                self._withdraw(world, area_id)

            if name in flooded:
                world.risks.pop(area_id, None)
                if level == "ok" and was != "ok":
                    world.say("Sentinel", f"Rain has eased at {name}. Check it is dry, then clear it.")
                continue
            if level == "ok":
                if world.risks.pop(area_id, None):
                    world.say("Sentinel", f"{name} is no longer at risk of flooding.")
                continue

            if area_id not in world.risks:
                shape = Polygon([world.roads.to_xy(lon, lat) for lon, lat in ring])
                world.risks[area_id] = Risk(area_id, name, ring, shape, total)
                world.say(
                    "Sentinel",
                    f"{name} is at risk: {total:.0f} mm of rain over 24 hours. "
                    "Trucks will avoid it where they can.",
                    "alert",
                )
            world.risks[area_id].rain = total
            if level == "flood":
                self._ask_to_close(world, world.risks[area_id])
        changed = before != set(world.risks)
        if changed:
            world.refresh_floods()
        world.touch()
        return changed

    def _ask_to_close(self, world: World, risk: Risk) -> None:
        asked = any(a.kind == "close_area" and a.ref == risk.id for a in world.approvals.values())
        if asked or risk.id in self.kept_open:
            return
        inside = [t.id for t in world.trucks.values()
                  if t.status is not Status.IDLE and t.in_flood([risk.area])]
        warning = f" {' and '.join(inside)} would have to stop there." if inside else ""
        approval = Approval(
            world.new_id("a"), "close_area", risk.id,
            f"Close the roads at {risk.name}?",
            f"{risk.rain:.0f} mm of rain over 24 hours is likely to flood it. "
            f"{len(world.roads.edges_touching(risk.area))} road sections would close.{warning}",
            "Close roads", "Keep open",
        )
        world.approvals[approval.id] = approval
        world.say("Sentinel", f"Needs your decision: {approval.title}", "alert")

    def _withdraw(self, world: World, area_id: str) -> None:
        for a in list(world.approvals.values()):
            if a.kind == "close_area" and a.ref == area_id:
                del world.approvals[a.id]

    def forget_rain(self, world: World) -> None:
        for area_id, *_ in WATCH_AREAS:
            self._withdraw(world, area_id)
        self.levels.clear()
        self.kept_open.clear()
        world.risks.clear()
        world.refresh_floods()

    # -- floods ------------------------------------------------------------

    def flood(self, world: World, ring: list[list[float]], area: Polygon, name: str | None) -> Flood:
        fid = world.new_id("f")
        number = len([f for f in world.floods.values() if f.name.startswith("Flood zone")]) + 1
        flood = Flood(fid, name or f"Flood zone {number}", ring, area)
        flood.roads_blocked = len(world.roads.edges_touching(area))
        world.floods[fid] = flood
        for risk in [r for r in world.risks.values() if r.name == flood.name]:
            del world.risks[risk.id]
            self._withdraw(world, risk.id)
        world.refresh_floods()
        world.say("Sentinel", f"{flood.name}: {flood.roads_blocked} road sections closed.", "alert")
        return flood

    def clear(self, world: World, flood: Flood) -> None:
        del world.floods[flood.id]
        # A person says it is clear, so do not ask to close it again straight away.
        self.kept_open |= {a[0] for a in WATCH_AREAS if a[1] == flood.name}
        world.refresh_floods()
        world.say("Sentinel", f"{flood.name} has cleared. Its roads are open again.")


class Needs:
    """Turns falling supplies and SOS messages into orders."""

    # -- SOS messages ------------------------------------------------------

    def receive(self, world: World, text: str) -> Sos:
        sos = Sos(world.new_id("s"), text, world.clock)
        world.sos[sos.id] = sos
        world.touch()
        return sos

    def cannot_read(self, world: World, sos: Sos, reason: str) -> None:
        sos.status, sos.reason = "review", f"{reason} Please read it yourself."
        world.say("Needs", "An SOS message needs you to read it.", "alert")

    def understand(self, world: World, sos: Sos, report: SosReport) -> None:
        """Act on a clear report; hand an unclear one to a person."""
        sos.summary, sos.language = report.summary, report.language
        sos.shelter, sos.people = report.nearest_shelter, report.people
        sos.items = list(dict.fromkeys(report.items))
        sos.vulnerable, sos.urgency = report.vulnerable, report.urgency
        sos.rescue = report.needs_rescue
        world.say("Needs", f"Read an SOS in {sos.language}: {sos.summary}", "info")
        if sos.rescue:
            world.say("Needs", "That SOS needs a rescue team as well as supplies.", "alert")

        doubts = []
        if not report.asks_for_help:
            doubts.append("It may not be a request for help.")
        if sos.shelter is None:
            doubts.append("It doesn't say clearly where they are.")
        if not sos.people or sos.people < 1:
            sos.people = None
            doubts.append("It doesn't say how many people.")
        elif sos.people > SOS_AUTO_LIMIT:
            doubts.append(f"{sos.people:,} people is a lot. Check before sending.")
        if not sos.items:
            doubts.append("It doesn't say what they need.")
        if doubts:
            sos.status, sos.reason = "review", " ".join(doubts)
            world.say("Needs", "That SOS needs a check before anything is sent.", "alert")
        else:
            self.send_help(world, sos)

    def send_help(self, world: World, sos: Sos) -> None:
        sos.status, sos.reason = "sending", ""
        shelter = world.shelters[sos.shelter]
        parts = []
        for item in sos.items:
            qty = math.ceil(sos.people * USE_PER_PERSON_HOUR[item] * SOS_HOURS)
            order = Order(world.new_id("o"), shelter.id, item, qty, world.clock, sos=sos.id)
            world.orders[order.id] = order
            parts.append(amount(qty, item))
        world.say(
            "Needs",
            f"Ordered {' and '.join(parts)} for {sos.people:,} people near {shelter.name}. "
            f"Priority: {sos.urgency}.",
            "action",
        )

    # -- routine top-ups ---------------------------------------------------

    def step(self, world: World) -> bool:
        waiting = {
            (o.shelter, o.item) for o in world.orders.values()
            if o.status != "delivered" and not o.sos
        }
        raised = False
        for shelter in world.shelters.values():
            for item, hours in shelter.cover.items():
                if hours >= REORDER_BELOW_HOURS or (shelter.id, item) in waiting:
                    continue
                qty = math.ceil(shelter.use_per_hour(item) * TOP_UP_HOURS)
                order = Order(world.new_id("o"), shelter.id, item, qty, world.clock)
                world.orders[order.id] = order
                world.say(
                    "Needs",
                    f"{shelter.name} has {hours:.0f} h of {ITEM_NAME[item]} left "
                    f"for {shelter.people} people. Ordered {amount(qty, item)}.",
                )
                raised = True
        return raised


class Supply:
    """Knows who has stock, and reserves it."""

    def holders(self, world: World, order: Order) -> list[Supplier]:
        """Suppliers able to fill the order; failing that, whoever has any."""
        full = [s for s in world.suppliers.values() if s.stock[order.item] >= order.qty]
        return full or [s for s in world.suppliers.values() if s.stock[order.item] >= 1]

    def reserve(self, world: World, order: Order, supplier: Supplier) -> None:
        wanted = order.qty
        order.qty = int(min(order.qty, supplier.stock[order.item]))
        supplier.stock[order.item] -= order.qty
        order.supplier = supplier.id
        if order.qty < wanted:
            world.say(
                "Supply",
                f"No supplier has {amount(wanted, order.item)}. "
                f"{supplier.name} can send {amount(order.qty, order.item)}.",
                "alert",
            )

    def unload(self, world: World, truck: Truck) -> None:
        """An undelivered load only counts as stock once it is back at the depot."""
        if truck.cargo:
            item, qty = truck.cargo
            world.suppliers[truck.depot].stock[item] += qty
            truck.cargo = None
            world.say("Supply", f"{truck.id} brought back {amount(qty, item)}.", "info", truck.id)


class Route:
    """Keeps every truck on a road that is safe to drive."""

    def recheck(self, world: World) -> None:
        """Run after any flood change."""
        for truck in world.trucks.values():
            if truck.status is Status.IDLE:
                continue
            truck.abandoned = []
            if truck.in_flood(world.flood_areas):
                self._catch(world, truck)
            elif truck.moving and truck.route_hits(world.flood_areas):
                self._reroute(world, truck)
            elif truck.moving:
                self._find_better(world, truck)
            else:
                self._resume(world, truck)
        world.touch()

    def _catch(self, world: World, truck: Truck) -> None:
        if truck.status is not Status.CAUGHT:
            truck.status = Status.CAUGHT
            world.say("Route", f"{truck.id} is inside the flood zone. Told to stop.", "alert", truck.id)

    def _reroute(self, world: World, truck: Truck) -> None:
        old_minutes, old_path = truck.minutes_left(), truck.path(world.roads)
        legs = truck.plan(world.roads, truck.goal, world.flood_areas)
        truck.abandoned = old_path
        if legs is None:
            truck.status = Status.WAITING
            world.say("Route", f"{truck.id} has no dry road ahead. Stopped on safe ground.", "alert", truck.id)
            return
        truck.follow(legs, truck.goal)
        truck.reroutes += 1
        extra = truck.minutes_left() - old_minutes
        change = f"{mins(extra)} longer" if extra >= 1 else "no extra time"
        world.say(
            "Route",
            f"{truck.id} rerouted around the flood. {truck.km_left():.1f} km to go, {change}.",
            "action",
            truck.id,
        )

    def _find_better(self, world: World, truck: Truck) -> None:
        """Switch road if another is clearly quicker, or keeps clear of water."""
        legs = truck.plan(world.roads, truck.goal, world.flood_areas)
        if legs is None:
            return
        minutes, cost = truck.minutes_left(), truck.cost_left(world.roads)
        old_legs, old_metres, old_path = truck.legs, truck.metres, truck.path(world.roads)
        truck.follow(legs, truck.goal)
        if cost - truck.cost_left(world.roads) < WORTH_SWITCHING_MINUTES:
            truck.legs, truck.metres = old_legs, old_metres
            return
        saved = minutes - truck.minutes_left()
        if saved >= 1:
            text = f"{truck.id} switched to a quicker road, saving {mins(saved)}."
        else:
            truck.abandoned = old_path
            truck.reroutes += 1
            text = f"{truck.id} took a safer road away from the water, {mins(-saved)} longer."
        world.say("Route", text, "action", truck.id)

    def _resume(self, world: World, truck: Truck) -> None:
        legs = truck.plan(world.roads, truck.goal, world.flood_areas)
        if legs is None:
            truck.status = Status.WAITING
            return
        truck.follow(legs, truck.goal)
        truck.status = Status.DELIVERING if truck.order_id else Status.RETURNING
        world.say("Route", f"{truck.id} is moving again. {mins(truck.minutes_left())} to go.", "action", truck.id)

    def send_home(self, world: World, truck: Truck) -> None:
        truck.order_id = None
        truck.abandoned = []
        goal = world.suppliers[truck.depot].node
        truck.goal = goal
        if truck.status is Status.CAUGHT:
            return  # heads home once the water drops
        legs = truck.plan(world.roads, goal, world.flood_areas)
        if legs is None:
            truck.status = Status.WAITING
            return
        truck.follow(legs, goal)
        truck.status = Status.RETURNING


class Coordinator:
    """Matches orders to trucks, and asks a person when roads run out."""

    def __init__(self, supply: Supply, route: Route):
        self.supply = supply
        self.route = route
        self.declined: set[tuple[str, str]] = set()
        self.warned: set[str] = set()

    def floods_changed(self) -> None:
        self.declined.clear()  # new conditions, so it is fair to ask again

    def step(self, world: World) -> None:
        self._withdraw_stale(world)
        waiting = [o for o in world.orders.values() if o.status == "open"]
        waiting.sort(
            key=lambda o: SOS_RANK[world.sos[o.sos].urgency] if o.sos
            else world.shelters[o.shelter].cover[o.item]
        )
        for order in waiting:
            self._dispatch(world, order)
        for truck in world.trucks.values():
            if truck.order_id and truck.status in (Status.CAUGHT, Status.WAITING):
                self._handle_stuck(world, truck)

    # -- dispatch ----------------------------------------------------------

    def _dispatch(self, world: World, order: Order) -> None:
        shelter = world.shelters[order.shelter]
        holders = self.supply.holders(world, order)
        if not holders:
            if order.id not in self.warned:
                self.warned.add(order.id)
                world.say("Supply", f"No supplier has any {ITEM_NAME[order.item]} left.", "alert")
            return

        options = []
        for supplier in holders:
            edges = world.roads.route(supplier.node, shelter.node)
            if edges is not None:
                options.append((minutes_of(edges), supplier, edges))
        if not options:
            self._ask_for_boat(world, shelter)
            return

        # Compare arrival times, counting the wait for a truck that is nearly back:
        # a close truck in 5 minutes can beat one across the city now.
        choices = []
        for minutes, supplier, edges in options:
            for t in world.trucks.values():
                if t.depot == supplier.id and t.status in (Status.IDLE, Status.RETURNING):
                    wait = 0 if t.status is Status.IDLE else t.minutes_left()
                    choices.append((wait + minutes, wait, t, minutes, supplier, edges))
        if choices:
            _, wait, truck, minutes, supplier, edges = min(choices, key=lambda c: c[:2])
            if wait > 0:
                return  # retried the moment that truck is back
            self.supply.reserve(world, order, supplier)
            order.status, order.truck = "on_road", truck.id
            truck.order_id = order.id
            truck.cargo = (order.item, order.qty)
            truck.status = Status.DELIVERING
            truck.reroutes = 0
            truck.follow([Leg.along(e) for e in edges], shelter.node)
            world.say(
                "Coordinator",
                f"{truck.id} is taking {amount(order.qty, order.item)} from {supplier.name} "
                f"to {shelter.name}. {km_of(edges):.1f} km, about {mins(minutes)}.",
                "action",
                truck.id,
            )
        # Otherwise every truck is busy; the order is retried when one returns.

    # -- asking a person ---------------------------------------------------

    def _road_open(self, world: World, shelter: Shelter) -> bool:
        return any(world.reachable(s.node, shelter.node) for s in world.suppliers.values())

    def _ask(self, world: World, approval: Approval) -> None:
        key = (approval.kind, approval.ref)
        already = any((a.kind, a.ref) == key for a in world.approvals.values())
        if already or key in self.declined:
            return
        world.approvals[approval.id] = approval
        world.say("Coordinator", f"Needs your decision: {approval.title}", "alert")

    def _ask_for_boat(self, world: World, shelter: Shelter) -> None:
        self._ask(world, Approval(
            world.new_id("a"), "boat", shelter.id,
            f"Send a boat to {shelter.name}?",
            f"Floods have cut every road to its {shelter.people} people. "
            f"A boat team would take about {BOAT_MINUTES} min.",
            "Send boat", "Wait for roads",
        ))

    def _handle_stuck(self, world: World, truck: Truck) -> None:
        order = world.orders[truck.order_id]
        shelter = world.shelters[order.shelter]
        if not self._road_open(world, shelter):
            self._ask_for_boat(world, shelter)
            return
        if order.sos:
            why = f"It answers an SOS from {world.sos[order.sos].people:,} people."
        else:
            why = f"The shelter has {shelter.cover[order.item]:.1f} h left."
        self._ask(world, Approval(
            world.new_id("a"), "replace_truck", order.id,
            f"Replace {truck.id}'s delivery to {shelter.name}?",
            f"{truck.id} is stuck with {amount(order.qty, order.item)}. "
            f"{why} A second truck can still get through.",
            "Send another truck", f"Wait for {truck.id}",
        ))

    def _withdraw_stale(self, world: World) -> None:
        """Drop questions that no longer need an answer."""
        for approval in list(world.approvals.values()):
            if approval.kind == "close_area":
                continue  # Sentinel withdraws these as the rain changes
            if approval.kind == "boat":
                stale = self._road_open(world, world.shelters[approval.ref])
            else:
                order = world.orders[approval.ref]
                truck = world.trucks.get(order.truck or "")
                stale = truck is None or truck.moving or not self._road_open(
                    world, world.shelters[order.shelter]
                )
            if stale:
                del world.approvals[approval.id]
                world.touch()

    def decide(self, world: World, approval: Approval, approved: bool) -> None:
        del world.approvals[approval.id]
        world.say("You", approval.approve if approved else approval.decline, "action")
        if not approved:
            self.declined.add((approval.kind, approval.ref))
        elif approval.kind == "replace_truck":
            # Back to "open": the step below sends it with another truck.
            self._release_truck(world, world.orders[approval.ref])
        else:
            self._send_boat(world, world.shelters[approval.ref])
        self.step(world)

    def _release_truck(self, world: World, order: Order) -> None:
        """Take the order off its stuck truck, which keeps its load on board."""
        truck = world.trucks[order.truck]
        order.truck, order.supplier, order.status = None, None, "open"
        self.route.send_home(world, truck)

    def _send_boat(self, world: World, shelter: Shelter) -> None:
        for order in world.orders.values():
            if order.shelter != shelter.id or order.status not in ("open", "on_road"):
                continue
            if order.truck:
                if world.trucks[order.truck].moving:
                    continue
                self._release_truck(world, order)
            holders = self.supply.holders(world, order)
            if not holders:
                continue
            self.supply.reserve(world, order, holders[0])
            order.status, order.due = "by_boat", world.clock + BOAT_MINUTES
            world.say(
                "Coordinator",
                f"Boat team is taking {amount(order.qty, order.item)} to {shelter.name}. "
                f"About {BOAT_MINUTES} min.",
                "action",
            )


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
