"""Dispatch a shared signal to independently managed accounts."""

import logging
import os
import sqlite3
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Protocol

from .domain import EASTERN, Signal
from .ledger import Ledger
from .signals import SignalStore

log = logging.getLogger(__name__)


def flag(name, default):
    value = os.getenv(name, default).strip().lower()
    if value not in ("true", "false"):
        raise ValueError(f"{name} must be true or false")
    return value == "true"


def cents(name, default):
    amount = Decimal(os.getenv(name, default))
    if (
        not amount.is_finite()
        or not 0 < amount <= Decimal("92233720368547758.07")
        or amount * 100 != int(amount * 100)
    ):
        raise ValueError(
            f"{name} must be a positive amount with at most two decimal places"
        )
    return int(amount * 100)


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


@dataclass(frozen=True)
class ExecutionConfig:
    paper: bool = True
    initial_cash: int = 100000
    risk: PaperRisk = PaperRisk()

    @classmethod
    def from_env(cls):
        if flag("LIVE_ENABLED", "false"):
            raise ValueError("Live execution is unavailable. Set LIVE_ENABLED=false.")
        if not flag("PAPER_ENABLED", "true"):
            return cls(paper=False)
        return cls(
            True,
            cents("PAPER_INITIAL_BALANCE", "1000"),
            PaperRisk(
                Decimal(os.getenv("PAPER_POSITION_RATIO", "0.10")),
                cents("PAPER_MAX_ORDER_SIZE", "50"),
                cents("PAPER_MIN_ORDER_SIZE", "2"),
            ),
        )


class Executor(Protocol):
    name: str

    def has_position(self, game_id: str) -> bool: ...
    def execute(self, signal: Signal) -> str: ...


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
        if signal.game.start <= datetime.now(EASTERN):
            return "EXPIRED"
        stake = self.ledger.record(signal, self.risk.size)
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


class Dispatcher:
    def __init__(self, store: SignalStore, executors: tuple[Executor, ...]):
        if len({e.name for e in executors}) != len(executors):
            raise ValueError("Executor names must be unique")
        self.store = store
        self.executors = executors

    def needs_analysis(self, game_id):
        if not self.executors:
            return True
        for executor in self.executors:
            try:
                if not executor.has_position(game_id):
                    return True
            except Exception:
                log.exception("%s position check failed", executor.name)
                return True
        return False

    def dispatch(self, signal: Signal) -> bool:
        self.store.save(signal)
        log.info(
            "%s | Signal %s | %s", signal.game.name, signal.signal_id, signal.decision
        )
        if signal.pick is None:
            return True
        ok = True
        for executor in self.executors:
            try:
                if executor.has_position(signal.game.game_id):
                    status = "DUPLICATE"
                else:
                    status = executor.execute(signal)
            except Exception:
                log.exception(
                    "%s failed for signal %s", executor.name, signal.signal_id
                )
                status = "ERROR"
                ok = False
            log.info("%s | %s | %s", signal.signal_id, executor.name, status)
            try:
                self.store.outcome(signal.signal_id, executor.name, status)
            except sqlite3.Error:
                log.exception(
                    "Cannot record %s outcome for %s", executor.name, signal.signal_id
                )
                ok = False
        return ok
