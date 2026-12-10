"""Needs: turns falling supplies and SOS messages into orders."""

import math

from ..scenario import ITEM_NAME, USE_PER_PERSON_HOUR
from ..sos import SosReport
from ..world import Order, Sos, World
from .wording import amount

REORDER_BELOW_HOURS = 6
TOP_UP_HOURS = 5
SOS_HOURS = 12  # how long supplies sent to an SOS should last
SOS_AUTO_LIMIT = 500  # more people than this needs a person's OK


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
