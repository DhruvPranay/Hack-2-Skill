"""The comparison must be fair, safe and match the saved figures."""

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from app.compare import Trial  # noqa: E402
from app.weather import Storm  # noqa: E402
from test_relief import BACKEND, ROADS  # noqa: E402

STORM = Storm(BACKEND / "data" / "storm.json")
SAVED = json.loads((BACKEND / "data" / "comparison.json").read_text("utf-8"))


def test_every_plan_starts_from_the_same_city():
    worlds = [Trial(ROADS, STORM, plan).world for plan in SAVED["plans"]]
    for world in worlds[1:]:
        assert world.shelters == worlds[0].shelters
        assert world.suppliers == worlds[0].suppliers
        assert world.trucks == worlds[0].trucks
        assert world.roads.blocked == worlds[0].roads.blocked


def test_a_trial_leaves_the_live_roads_alone():
    ROADS.set_floods([])
    trial = Trial(ROADS, STORM, "agents")
    assert trial.world.roads.blocked and not ROADS.blocked


@pytest.mark.parametrize("plan", SAVED["plans"])
def test_run_is_safe_and_matches_the_saved_figures(plan):
    trial = Trial(ROADS, STORM, plan)
    world = trial.world
    water_before = sum(s.stock["water"] for s in world.suppliers.values())
    for count in range(trial.hours * 300):
        trial.step(count)
        wet = [area for _, area in trial.water.values()]
        assert not any(t.moving and t.in_flood(wet) for t in world.trucks.values())
    water = sum(s.stock["water"] for s in world.suppliers.values())
    water += sum(t.cargo[1] for t in world.trucks.values() if t.cargo and t.cargo[0] == "water")
    water += sum(o.qty for o in world.orders.values()
                 if o.item == "water" and o.status == "delivered")
    assert water == water_before
    assert len(trial.water) == 4  # everyone faced all the water
    assert trial.result() == SAVED["plans"][plan]["runs"]["0"], (
        "The saved figures are out of date. Run backend/scripts/build_comparison.py"
    )