import logging
from dataclasses import dataclass
from datetime import datetime

from ..domain.game import EASTERN
from ..risk.manager import PaperRisk
from ..storage.positions import Ledger

log = logging.getLogger(__name__)


@dataclass
class PaperExecutor:
    ledger: Ledger
    risk: PaperRisk
    name = "paper"

    def has_position(self, game_id):
        return self.ledger.exists(game_id)

    def execute(self, signal):
        if signal.pick is None:
            return "SKIPPED"
        if signal.expired(datetime.now(EASTERN)):
            return "EXPIRED"
        try:
            stake = self.ledger.record(signal, self.risk.size)
        except TimeoutError:
            return "EXPIRED"
        if stake is None:
            return "DUPLICATE"
        if not stake:
            return "RISK_REJECTED"
        log.info(
            "Paper buy | %s %.2f @ %s | Model probability %.1f%%",
            signal.pick.team,
            stake / 100,
            signal.pick.price,
            signal.pick.probability * 100,
        )
        return "FILLED"
