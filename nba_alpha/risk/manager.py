from dataclasses import dataclass
from decimal import Decimal

from .exposure import PER_CENT, SCALE, Exposure
from .limits import Limits


@dataclass(frozen=True)
class PaperRisk:
    ratio: Decimal = Decimal("0.10")
    cap: int = 5000
    minimum: int = 200

    def __post_init__(self):
        if not self.ratio.is_finite() or not 0 < self.ratio <= 1:
            raise ValueError("PAPER_POSITION_RATIO must be in (0, 1]")
        if not 0 < self.minimum <= self.cap:
            raise ValueError("Invalid paper order limits")

    def size(self, cash: int) -> int:
        stake = min(self.cap, int(cash * self.ratio))
        return stake if stake >= self.minimum else 0

    def budget(self, exposure: Exposure, limits: Limits) -> Decimal:
        per_order = self.size(exposure.cash // PER_CENT) * PER_CENT
        return Decimal(min(per_order, exposure.remaining(limits))) / SCALE
