"""Route: keeps every truck on a road that is safe to drive."""

from ..trucks import Status, Truck
from ..world import World
from .wording import mins

WORTH_SWITCHING_MINUTES = 3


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
            text = f"{truck.id} has no dry road ahead. Stopped on safe ground."
            world.say("Route", text, "alert", truck.id)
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
        text = f"{truck.id} is moving again. {mins(truck.minutes_left())} to go."
        world.say("Route", text, "action", truck.id)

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
