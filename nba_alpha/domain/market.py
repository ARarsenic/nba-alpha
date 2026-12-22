from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal


@dataclass(frozen=True)
class Market:
    condition: str
    prices: dict[str, Decimal]


TICKS = {Decimal(v) for v in ("0.1", "0.01", "0.005", "0.0025", "0.001", "0.0001")}


@dataclass(frozen=True)
class Level:
    price: Decimal
    size: Decimal


@dataclass(frozen=True)
class Book:
    condition: str
    asset_id: str
    team: str
    timestamp: datetime
    tick: Decimal
    minimum: Decimal
    rate: Decimal
    bids: tuple[Level, ...]
    asks: tuple[Level, ...]

    def __post_init__(self):
        if not self.timestamp or self.timestamp.tzinfo is None:
            raise ValueError("Missing book time")
        if self.tick not in TICKS or not self.minimum.is_finite() or self.minimum <= 0:
            raise ValueError("Invalid tick or minimum")
        if not self.rate.is_finite() or not 0 <= self.rate <= 1:
            raise ValueError("Invalid fee rate")
        for side, descending in ((self.bids, True), (self.asks, False)):
            previous = None
            for level in side:
                p = level.price
                if (
                    not p.is_finite()
                    or not 0 < p < 1
                    or p % self.tick
                    or not level.size.is_finite()
                    or level.size <= 0
                ):
                    raise ValueError("Invalid order book level")
                if previous is not None and (
                    p >= previous if descending else p <= previous
                ):
                    raise ValueError("Unsorted or duplicate order book price")
                previous = p
