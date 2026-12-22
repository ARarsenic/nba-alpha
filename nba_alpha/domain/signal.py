from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from .game import Game
from .prediction import Pick


@dataclass(frozen=True)
class Signal:
    signal_id: str
    game: Game
    condition: str
    home_price: Decimal
    away_price: Decimal
    model: str
    response_json: str
    pick: Pick | None
    decision: str
    prediction_id: str | None = None
    expires_at: datetime | None = None

    def expired(self, now: datetime) -> bool:
        return now >= self.game.start or (
            self.expires_at is not None and now >= self.expires_at
        )
