"""Select a side in Python using independent basketball probabilities."""

import json
from uuid import uuid4

from ..domain.game import Game
from ..domain.market import Market
from ..domain.prediction import Pick, validate_blind
from ..domain.signal import Signal
from .edge import MIN_RAW_EDGE


def decide(game: Game, market: Market, response: dict) -> Pick | None:
    home, away = validate_blind(response)
    if response["data_quality"] == "LOW":
        return None
    values = {game.home: home, game.away: away}
    team = max(values, key=lambda side: values[side] - market.prices[side])
    price = market.prices[team]
    if values[team] - price < MIN_RAW_EDGE:
        return None
    return Pick(team, values[team], price, response["reasoning"])


def evaluate_signal(
    game, market, model, response, *, prediction_id=None, expires_at=None
):
    pick = decide(game, market, response)
    decision = (
        "LOW_DATA_QUALITY"
        if response["data_quality"] == "LOW"
        else ("BUY" if pick else "BELOW_EDGE")
    )
    return Signal(
        uuid4().hex,
        game,
        market.condition,
        market.prices[game.home],
        market.prices[game.away],
        model,
        json.dumps(response, allow_nan=False, ensure_ascii=False),
        pick,
        decision,
        prediction_id,
        expires_at,
    )
