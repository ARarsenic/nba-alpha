"""Application settings and environment parsing."""

import os
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path

from .execution.live import validate_live_mode
from .risk.limits import Limits
from .risk.manager import PaperRisk

ROOT = Path(__file__).resolve().parents[1]
DB = ROOT / "data" / "simulation.db"


def flag(name, default):
    value = os.getenv(name, default).strip().lower()
    if value not in ("true", "false"):
        raise ValueError(f"{name} must be true or false")
    return value == "true"


def cents(name, default):
    amount = Decimal(os.getenv(name, default))
    if (
        not amount.is_finite()
        or not 0 < amount <= Decimal("9223372036854.77")
        or amount * 100 != int(amount * 100)
    ):
        raise ValueError(
            f"{name} must be a positive amount with at most two decimal places"
        )
    return int(amount * 100)


def book_limits():
    return Limits(
        **{
            key: Decimal(os.getenv("BOOK_" + key.upper(), str(value)))
            for key, value in vars(Limits()).items()
        }
    )


@dataclass(frozen=True)
class ForecastConfig:
    ttl_minutes: int = 240
    reprice_minutes: int = 15
    auto_refresh: bool = False

    def __post_init__(self):
        if not 1 <= self.ttl_minutes <= 1440:
            raise ValueError("PREDICTION_TTL_MINUTES must be between 1 and 1440")
        if not 0 <= self.reprice_minutes <= 600:
            raise ValueError("REPRICE_INTERVAL_MINUTES must be between 0 and 600")

    @classmethod
    def from_env(cls):
        return cls(
            int(os.getenv("PREDICTION_TTL_MINUTES", "240")),
            int(os.getenv("REPRICE_INTERVAL_MINUTES", "15")),
            flag("PREDICTION_AUTO_REFRESH", "false"),
        )


@dataclass(frozen=True)
class ExecutionConfig:
    paper: bool = True
    initial_cash: int = 100000
    risk: PaperRisk = field(default_factory=PaperRisk)
    realistic: bool = True
    limits: Limits = field(default_factory=Limits)
    forecast: ForecastConfig = field(default_factory=ForecastConfig)

    @classmethod
    def from_env(cls):
        validate_live_mode(flag("LIVE_ENABLED", "false"))
        paper = flag("PAPER_ENABLED", "true")
        realistic = flag("REALISTIC_ENABLED", "true" if paper else "false")
        if not paper and not realistic:
            return cls(paper=False, realistic=False, forecast=ForecastConfig.from_env())
        return cls(
            paper,
            cents("PAPER_INITIAL_BALANCE", "1000"),
            PaperRisk(
                Decimal(os.getenv("PAPER_POSITION_RATIO", "0.10")),
                cents("PAPER_MAX_ORDER_SIZE", "50"),
                cents("PAPER_MIN_ORDER_SIZE", "2"),
            ),
            realistic,
            book_limits() if realistic else Limits(),
            ForecastConfig.from_env(),
        )
