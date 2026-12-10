"""Supply: knows who has stock, and reserves it."""

from ..trucks import Truck
from ..world import Order, Supplier, World
from .wording import amount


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
