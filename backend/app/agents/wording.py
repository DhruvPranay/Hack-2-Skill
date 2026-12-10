"""How quantities and times are written in the feed."""

from ..scenario import ITEM_NAME


def amount(qty: float, item: str) -> str:
    if item == "water":
        return f"{qty:,.0f} L of water"
    return f"{qty:,.0f} {ITEM_NAME[item]}"


def mins(value: float) -> str:
    return f"{max(1, round(value))} min"
