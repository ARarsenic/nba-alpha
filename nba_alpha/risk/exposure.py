"""Portfolio values in millionths of one account unit."""

from dataclasses import dataclass

from .limits import Limits

SCALE = 1_000_000
PER_CENT = SCALE // 100


@dataclass(frozen=True)
class Exposure:
    initial: int
    cash: int
    reserved: int
    losses: int

    def remaining(self, limits: Limits) -> int:
        # Pending costs count against both caps. Wins do not replenish the daily cap.
        return max(
            0,
            min(
                int(self.initial * limits.max_open_ratio) - self.reserved,
                int(self.initial * limits.daily_loss_ratio)
                - self.losses
                - self.reserved,
            ),
        )
