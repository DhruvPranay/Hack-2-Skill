"""Run the three ways of working through the storm at 12 start times, and save the result.

One run can turn on a single lucky or unlucky truck, so the app shows the middle
value of 12. Takes a few minutes. Run it again after changing the agents, the
scenario or the storm.

Run:  python backend/scripts/build_comparison.py
"""

import json
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from statistics import median

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))

from app.compare import Trial  # noqa: E402
from app.roads import RoadNetwork  # noqa: E402
from app.scenario import SHELTERS  # noqa: E402
from app.weather import Storm  # noqa: E402

DATA = BACKEND / "data"
PLANS = ("fixed", "own_way", "agents")
SHIFTS = range(-6, 6)


def one(job: tuple[str, int]) -> dict:
    plan, shift = job
    trial = Trial(RoadNetwork(DATA / "roads.json"), Storm(DATA / "storm.json"), plan, shift)
    return trial.run()


def main():
    jobs = [(plan, shift) for plan in PLANS for shift in SHIFTS]
    with ProcessPoolExecutor() as pool:
        results = dict(zip(jobs, pool.map(one, jobs), strict=False))

    plans = {}
    for plan in PLANS:
        runs = [results[plan, shift] for shift in SHIFTS]
        plans[plan] = {
            "peopleOut": round(median(r["peopleOut"] for r in runs)),
            "wait": round(median(r["wait"] for r in runs)),
            "strandedRuns": sum(r["stranded"] > 0 for r in runs),
            "runs": {str(shift): results[plan, shift] for shift in SHIFTS},
        }
        print(plan, {k: v for k, v in plans[plan].items() if k != "runs"})
    saved = {
        "storm": Storm(DATA / "storm.json").name,
        "runs": len(SHIFTS),
        "people": sum(s[4] for s in SHELTERS),
        "plans": plans,
    }
    (DATA / "comparison.json").write_text(json.dumps(saved, indent=1), "utf-8")


if __name__ == "__main__":
    main()
