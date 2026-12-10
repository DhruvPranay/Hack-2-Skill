"""Sentinel: watches for danger and marks it on the map."""

from shapely.geometry import Polygon

from ..scenario import WATCH_AREAS
from ..trucks import Status
from ..weather import HEAVY, Reading
from ..world import Approval, Flood, Risk, World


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
