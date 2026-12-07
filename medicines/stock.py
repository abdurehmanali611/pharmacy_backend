"""
Split selling: a pack (strip, box...) can be sold whole or by the loose unit (tablet...).

Stock is two numbers on the medicine: `quantity` (whole packs) and `loose_stock` (loose units
left from an opened pack, always fewer than one pack). Selling loose first uses the opened
pack and opens a new one automatically when it runs out.

Only packs that were stocked out to the dispensary (`dispensary_quantity`, part of `quantity`)
can be sold or opened.
"""
from decimal import ROUND_HALF_UP, Decimal

PACK = "pack"
LOOSE = "loose"
SALE_UNITS = (PACK, LOOSE)


class StockError(Exception):
    """Raised when a sale cannot be covered by the stock on hand."""

    def __init__(self, message):
        super().__init__(message)
        self.message = message


def pack_size(medicine):
    return max(1, int(medicine.pack_size or 1))


def is_splittable(medicine):
    return pack_size(medicine) > 1


def loose_label(medicine):
    return (medicine.loose_unit or "piece").lower()


def loose_unit_price(medicine):
    """Price of one loose unit: the manager's loose price, else pack price / pack size."""
    if medicine.loose_price is not None:
        return Decimal(medicine.loose_price)
    return (Decimal(medicine.price) / pack_size(medicine)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def loose_unit_cost(medicine):
    return (Decimal(medicine.cost) / pack_size(medicine)).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)


def unit_cost(medicine, sale_unit):
    return loose_unit_cost(medicine) if sale_unit == LOOSE else Decimal(medicine.cost)


def pack_equivalent(medicine, quantity, sale_unit):
    """How many whole packs a sale of `quantity` (in `sale_unit`) amounts to."""
    if sale_unit == LOOSE:
        return (Decimal(quantity) / pack_size(medicine)).quantize(Decimal("0.0001"))
    return Decimal(quantity)


def loose_capacity(medicine):
    """Everything on hand, counted in loose units."""
    return medicine.quantity * pack_size(medicine) + medicine.loose_stock


def stock_text(medicine):
    packs = f"{medicine.quantity} in whole packs"
    if is_splittable(medicine) and medicine.loose_stock:
        return f"{packs} + {medicine.loose_stock} {loose_label(medicine)}"
    return packs


def _not_ready(medicine):
    store = medicine.quantity - medicine.dispensary_quantity
    ready = f"{medicine.dispensary_quantity} ready to sell"
    if is_splittable(medicine) and medicine.loose_stock:
        ready += f" + {medicine.loose_stock} {loose_label(medicine)}"
    if store > 0:
        return StockError(f"{medicine.name}: only {ready}. Stock out more from the store first ({store} there).")
    return StockError(f"{medicine.name}: Insufficient stock. Available: {stock_text(medicine)}.")


def stock_out(medicine, quantity):
    """Move whole packs from the store to the dispensary. Caller saves."""
    store = medicine.quantity - medicine.dispensary_quantity
    if quantity > store:
        raise StockError(f"{medicine.name}: only {max(0, store)} left in the store.")
    medicine.dispensary_quantity += quantity


def deduct(medicine, quantity, sale_unit):
    """Take `quantity` (in `sale_unit`) out of stock, opening packs as needed. Caller saves."""
    if sale_unit == LOOSE:
        if not is_splittable(medicine):
            raise StockError(f"{medicine.name} is not sold loose.")
        size = pack_size(medicine)
        if medicine.loose_stock >= quantity:
            medicine.loose_stock -= quantity
            return
        need = quantity - medicine.loose_stock
        packs_to_open = -(-need // size)
        if packs_to_open > min(medicine.dispensary_quantity, medicine.quantity):
            raise _not_ready(medicine)
        medicine.quantity -= packs_to_open
        medicine.dispensary_quantity -= packs_to_open
        medicine.loose_stock = medicine.loose_stock + packs_to_open * size - quantity
        return
    if min(medicine.dispensary_quantity, medicine.quantity) < quantity:
        raise _not_ready(medicine)
    medicine.quantity -= quantity
    medicine.dispensary_quantity -= quantity


def restock(medicine, quantity, sale_unit):
    """Put a cancelled or edited sale back. Caller saves."""
    if sale_unit == LOOSE and is_splittable(medicine):
        extra_packs, medicine.loose_stock = divmod(medicine.loose_stock + quantity, pack_size(medicine))
        medicine.quantity += extra_packs
        medicine.dispensary_quantity += extra_packs
        return
    medicine.quantity += quantity
    medicine.dispensary_quantity += quantity


STOCK_FIELDS = ["quantity", "dispensary_quantity", "loose_stock", "updated_at"]
