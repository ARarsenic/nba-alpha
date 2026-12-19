import json
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from uuid import uuid4
from zoneinfo import ZoneInfo

EASTERN = ZoneInfo("America/New_York")


@dataclass(frozen=True)
class Game:
    game_id: str
    start: datetime
    away: str
    home: str

    @property
    def day(self):
        return self.start.astimezone(EASTERN).date().isoformat()

    @property
    def name(self):
        return f"{self.away} vs {self.home}"

    @property
    def slug(self):
        return f"nba-{self.away}-{self.home}-{self.day}".lower()


@dataclass(frozen=True)
class Market:
    condition: str
    prices: dict[str, Decimal]


@dataclass(frozen=True)
class Pick:
    team: str
    probability: Decimal
    price: Decimal
    reason: str


def decide(game: Game, market: Market, response: dict) -> Pick | None:
    if response["risk"] not in ("PASS", "FAIL") or response["action"] not in (
        "BUY",
        "SKIP",
    ):
        raise ValueError("Invalid model decision")
    if response["risk"] == "FAIL" or response["action"] == "SKIP":
        return None
    team = response["team"]
    reason = response["reason"]
    if (
        team not in (game.home, game.away)
        or not isinstance(reason, str)
        or not reason.strip()
    ):
        raise ValueError("Invalid team or explanation")
    probs = {
        game.home: response["home_probability"],
        game.away: response["away_probability"],
    }
    if any(type(p) not in (int, float) or not 0 <= p <= 1 for p in probs.values()):
        raise ValueError("Invalid probability")
    probs = {k: Decimal(str(v)) for k, v in probs.items()}
    if abs(sum(probs.values()) - 1) > Decimal("0.0001"):
        raise ValueError("Probabilities must sum to one")
    price = market.prices[team]
    if probs[team] - price < Decimal("0.05"):
        return None
    return Pick(team, probs[team], price, reason)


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

    @classmethod
    def evaluate(cls, game: Game, market: Market, model: str, response: dict):
        pick = decide(game, market, response)
        if response["risk"] == "FAIL":
            decision = "RISK_FAIL"
        elif response["action"] == "SKIP":
            decision = "MODEL_SKIP"
        elif not pick:
            decision = "BELOW_EDGE"
        else:
            decision = "BUY"
        return cls(
            uuid4().hex,
            game,
            market.condition,
            market.prices[game.home],
            market.prices[game.away],
            model,
            json.dumps(response, allow_nan=False, ensure_ascii=False),
            pick,
            decision,
        )
