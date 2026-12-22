import logging
from dataclasses import asdict, dataclass
from datetime import datetime
from decimal import Decimal

from ..domain.game import EASTERN
from ..domain.signal import Signal
from ..risk.limits import Limits
from ..risk.manager import PaperRisk
from ..storage.orders import BookAccount
from ..strategy.liquidity import estimate
from .base import BookSource

log = logging.getLogger(__name__)


@dataclass
class RealisticExecutor:
    account: BookAccount
    source: BookSource
    risk: PaperRisk
    limits: Limits
    name = "realistic"

    def has_position(self, game_id):
        return self.account.exists(game_id)

    def execute(self, signal: Signal):
        if not signal.pick:
            return "SKIPPED"
        if signal.expired(datetime.now(EASTERN)):
            return "EXPIRED"
        book = self.source.snapshot(signal.game, signal.condition, signal.pick.team)

        pick = signal.pick
        if book.team != pick.team or book.condition != signal.condition:
            raise ValueError("Unexpected execution target")
        with self.account.reservation(signal) as available:
            if not available:
                return "DUPLICATE"
            now = datetime.now(EASTERN)
            if signal.expired(now):
                return "EXPIRED"
            exposure = self.account.exposure(now.date().isoformat())
            budget = self.risk.budget(exposure, self.limits)
            result = estimate(
                book,
                pick.price,
                pick.probability,
                budget,
                Decimal(self.risk.minimum) / 100,
                self.limits,
                now,
            )
            policy = asdict(self.limits) | {"risk": asdict(self.risk)}
            self.account.record(signal, book, result, policy)
        if result.shares:
            log.info(
                "Realistic %s | %s shares | VWAP %.6f | Fee %.5f | Total %.6f | Net edge %.2f pp",
                pick.team,
                result.shares,
                result.vwap,
                result.fee,
                result.cost,
                result.net_edge * 100,
            )
        return result.status
