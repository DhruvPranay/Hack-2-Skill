"""Runs the agents on the real Chennai road data.  python -m pytest backend/tests"""

import random
import sys
from pathlib import Path

import pytest
from shapely.geometry import Point

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))

from app.agents import ReliefTeam  # noqa: E402
from app.roads import RoadNetwork  # noqa: E402
from app.trucks import Status  # noqa: E402
from app.world import World  # noqa: E402

ROADS = RoadNetwork(BACKEND / "data" / "roads.json")


@pytest.fixture
def team():
    ROADS.set_floods([])
    return ReliefTeam(World(ROADS))


def run(team, minutes, step=0.1):
    for _ in range(round(minutes / step)):
        team.advance(step)


def flood_at(team, xy, radius):
    area = Point(xy).buffer(radius)
    ring = [team.world.roads.to_lonlat(x, y) for x, y in area.exterior.coords]
    return team.add_flood(ring, area)


def delivering(team):
    return [t for t in team.world.trucks.values() if t.status is Status.DELIVERING]


def ahead(truck, metres):
    """A point further along the truck's route."""
    for line in truck.remaining_lines():
        if line.length > metres:
            return line.interpolate(metres).coords[0]
        metres -= line.length
    raise AssertionError("route too short")


def assert_safe(world):
    for truck in world.trucks.values():
        if truck.moving:
            assert not truck.route_hits(world.flood_areas), f"{truck.id} is driving into a flood"
            assert not truck.in_flood(world.flood_areas)


def test_opening_orders_are_dispatched_and_delivered(team):
    run(team, 1)
    assert len(delivering(team)) >= 4
    run(team, 120)
    done = [o for o in team.world.orders.values() if o.status == "delivered"]
    assert len(done) >= 6


def test_flood_across_route_reroutes_without_a_jump(team):
    run(team, 2)
    truck = max(delivering(team), key=lambda t: t.km_left())
    before = truck.xy
    flood_at(team, ahead(truck, 2500), 350)
    assert truck.xy == before
    assert truck.status is Status.DELIVERING
    assert truck.reroutes == 1
    assert truck.abandoned
    assert_safe(team.world)

    last = truck.xy
    for _ in range(600):
        team.advance(0.05)
        hop = Point(last).distance(Point(truck.xy))
        assert hop <= 50 * 1000 / 60 * 0.05 + 1  # never faster than the fastest road
        last = truck.xy
        assert_safe(team.world)


def test_truck_caught_in_flood_asks_for_a_replacement(team):
    run(team, 3)
    truck = max(delivering(team), key=lambda t: t.km_left())
    order = team.world.orders[truck.order_id]
    cargo = truck.cargo
    flood = flood_at(team, truck.xy, 120)
    assert truck.status is Status.CAUGHT
    approval = next(a for a in team.world.approvals.values() if a.kind == "replace_truck")
    team.coordinator.decide(team.world, approval, True)
    assert truck.order_id is None and truck.cargo == cargo  # the load is still on board
    assert order.truck != truck.id

    team.clear_flood(flood)
    assert truck.status is Status.RETURNING
    run(team, 180)
    assert order.status == "delivered"
    assert truck.cargo is None or truck.order_id


def test_cut_off_shelter_offers_a_boat(team):
    run(team, 1)
    shelter = team.world.shelters["velachery"]
    flood_at(team, team.world.roads.node_xy[shelter.node], 500)
    boats = [a for a in team.world.approvals.values() if a.kind == "boat" and a.ref == shelter.id]
    assert len(boats) == 1
    team.coordinator.decide(team.world, boats[0], True)
    run(team, 61)
    done = [o for o in team.world.orders.values()
            if o.shelter == shelter.id and o.status == "delivered"]
    assert done


def test_clearing_a_flood_withdraws_the_question(team):
    run(team, 1)
    shelter = team.world.shelters["velachery"]
    flood = flood_at(team, team.world.roads.node_xy[shelter.node], 500)
    assert team.world.approvals
    team.clear_flood(flood)
    assert not team.world.approvals


def test_declined_question_is_not_repeated(team):
    run(team, 1)
    shelter = team.world.shelters["velachery"]
    flood_at(team, team.world.roads.node_xy[shelter.node], 500)
    approval = next(a for a in team.world.approvals.values() if a.ref == shelter.id)
    team.coordinator.decide(team.world, approval, False)
    run(team, 30)
    assert not [a for a in team.world.approvals.values() if a.ref == shelter.id]


@pytest.mark.parametrize("seed", range(6))
def test_random_floods_never_send_a_truck_into_water(team, seed):
    rng = random.Random(seed)
    floods = []
    world = team.world
    stock_start = sum(s.stock["water"] for s in world.suppliers.values())
    for _ in range(40):
        run(team, rng.uniform(1, 6))
        if floods and rng.random() < 0.4:
            team.clear_flood(floods.pop(rng.randrange(len(floods))))
        else:
            node = rng.randrange(len(ROADS.node_xy))
            floods.append(flood_at(team, ROADS.node_xy[node], rng.uniform(150, 1500)))
        assert_safe(world)
        if world.approvals and rng.random() < 0.6:
            approval = rng.choice(list(world.approvals.values()))
            team.coordinator.decide(world, approval, rng.random() < 0.7)
        assert_safe(world)
    # Nothing is created or lost: stock + on trucks + by boat + delivered is constant.
    total = sum(s.stock["water"] for s in world.suppliers.values())
    total += sum(t.cargo[1] for t in world.trucks.values() if t.cargo and t.cargo[0] == "water")
    total += sum(o.qty for o in world.orders.values()
                 if o.item == "water" and o.status in ("by_boat", "delivered"))
    assert total == stock_start
