"""Immediate taker buy simulation."""

from datetime import datetime
from decimal import Decimal

from ..domain.market import Book
from ..domain.order import Estimate, Fill
from ..risk.limits import Limits
from .costs import LOT, affordable, taker_fee
from .edge import net_edge_at_price


def estimate(
    book: Book,
    reference: Decimal,
    probability: Decimal,
    budget: Decimal,
    minimum: Decimal,
    limits: Limits,
    now: datetime,
) -> Estimate:
    def reject(status):
        return Estimate(status, budget, reference, probability)

    age = Decimal(str((now - book.timestamp).total_seconds()))
    if age > limits.max_age_seconds or age < -2:
        return reject("STALE_BOOK")
    if not book.asks or not book.bids:
        return reject("EMPTY_BOOK")
    ask, bid = book.asks[0].price, book.bids[0].price
    if not 0 < ask - bid <= limits.max_spread:
        return reject("BAD_SPREAD")
    if ask > reference + limits.max_slippage:
        return reject("PRICE_MOVED")
    if budget < minimum or budget <= limits.fixed_cost:
        return reject("RISK_REJECTED")
    # Only count liquidity inside the price band. Cap exit capacity separately.
    asks = [
        level for level in book.asks if level.price <= reference + limits.max_slippage
    ]
    asks = [
        level
        for level in asks
        if net_edge_at_price(probability, level.price, book.rate) >= limits.min_net_edge
    ]
    if not asks:
        return reject("NET_EDGE")
    depth = sum(level.price * level.size for level in asks)
    exits = sum(
        level.size for level in book.bids if level.price >= bid - limits.max_slippage
    )
    remaining = budget - limits.fixed_cost
    notional_limit = depth * limits.participation
    capacity = exits * limits.participation
    fills = []
    for level in asks:
        price = level.price
        qty = affordable(
            price,
            book.rate,
            min(level.size, capacity, notional_limit / price),
            remaining,
        )
        if qty <= 0:
            if level.size < LOT:
                continue
            break
        fill = Fill(price, qty, taker_fee(qty, price, book.rate))
        fills.append(fill)
        capacity -= qty
        remaining -= fill.cost
        notional_limit -= qty * price
        if level.size - qty >= LOT:
            break
    result = Estimate(
        "FILLED",
        budget,
        reference,
        probability,
        tuple(fills),
        limits.fixed_cost,
        depth,
        exits,
    )
    if (
        result.shares < book.minimum
        or result.cost - result.fee - result.fixed < minimum
    ):
        return reject("INSUFFICIENT_DEPTH")
    if result.net_edge < limits.min_net_edge:
        return reject("NET_EDGE")
    return result
