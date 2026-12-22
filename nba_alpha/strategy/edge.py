"""Probability margins per share."""

from decimal import Decimal

from .costs import fee_per_share

MIN_RAW_EDGE = Decimal("0.05")


def net_edge_at_price(probability: Decimal, price: Decimal, rate: Decimal) -> Decimal:
    return probability - price - fee_per_share(price, rate)
