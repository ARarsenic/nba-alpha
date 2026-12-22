from dataclasses import dataclass
from decimal import Decimal


@dataclass(frozen=True)
class Limits:
    participation: Decimal = Decimal("0.05")
    max_slippage: Decimal = Decimal("0.01")
    max_spread: Decimal = Decimal("0.02")
    min_net_edge: Decimal = Decimal("0.05")
    max_age_seconds: Decimal = Decimal(15)
    max_open_ratio: Decimal = Decimal("0.30")
    daily_loss_ratio: Decimal = Decimal("0.15")
    fixed_cost: Decimal = Decimal(0)

    def __post_init__(self):
        for name, value in vars(self).items():
            if not value.is_finite() or value < 0:
                raise ValueError(f"Invalid {name}")
            if name not in ("max_age_seconds", "fixed_cost") and value > 1:
                raise ValueError(f"{name} cannot exceed one")
        if not all(
            (
                self.participation,
                self.max_age_seconds,
                self.max_open_ratio,
                self.daily_loss_ratio,
            )
        ):
            raise ValueError("Depth, freshness and exposure limits must be positive")
        if self.fixed_cost != self.fixed_cost.quantize(Decimal("0.000001")):
            raise ValueError("Use at most six decimals for fixed costs")
