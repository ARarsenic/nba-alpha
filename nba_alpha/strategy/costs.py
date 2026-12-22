"""Taker fees for exponent-one markets and fee-inclusive sizing."""

from decimal import ROUND_HALF_UP, Decimal

LOT = Decimal("0.01")
FEE_UNIT = Decimal("0.00001")


def fee_per_share(price: Decimal, rate: Decimal) -> Decimal:
    return rate * price * (1 - price)


def taker_fee(size: Decimal, price: Decimal, rate: Decimal) -> Decimal:
    return (size * fee_per_share(price, rate)).quantize(
        FEE_UNIT, rounding=ROUND_HALF_UP
    )


def affordable(price, rate, available, budget):
    """Binary search whole 0.01-share lots including rounded fees."""
    low = 0
    high = int(min(available, budget / price) / LOT)
    while low < high:
        mid = (low + high + 1) // 2
        quantity = mid * LOT
        if quantity * price + taker_fee(quantity, price, rate) <= budget:
            low = mid
        else:
            high = mid - 1
    return low * LOT
