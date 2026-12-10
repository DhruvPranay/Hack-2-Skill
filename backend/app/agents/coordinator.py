"""Coordinator: matches orders to trucks, and asks a person when roads run out."""

from ..roads import km_of, minutes_of
from ..scenario import ITEM_NAME
from ..trucks import Leg, Status, Truck
from ..world import Approval, Order, Shelter, World
from .route import Route
from .supply import Supply
from .wording import amount, mins

BOAT_MINUTES = 60
# Where an SOS sits in the queue, as if a shelter had this many hours left.
SOS_RANK = {"critical": -1, "high": 1, "normal": 4}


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
        self._send_best(world, order, shelter, options)

    def _send_best(self, world: World, order: Order, shelter: Shelter, options: list) -> None:
        """Send whichever free truck would get there first."""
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
            self.release_truck(world, world.orders[approval.ref])
        else:
            self._send_boat(world, world.shelters[approval.ref])
        self.step(world)

    def release_truck(self, world: World, order: Order) -> None:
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
                self.release_truck(world, order)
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
