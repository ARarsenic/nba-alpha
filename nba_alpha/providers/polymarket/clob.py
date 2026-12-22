"""Read-only SDK adapter for fresh market and order book snapshots."""

from decimal import Decimal

from ...domain.game import Game
from ...domain.market import Book, Level
from ..teams import team_code


def taker_rate(trading) -> Decimal:
    # Never infer a fee exemption from an absent schedule.
    if trading.fees_enabled is False:
        return Decimal(0)
    schedule = trading.fee_schedule
    if (
        trading.fees_enabled is not True
        or schedule is None
        or schedule.exponent != 1
        or schedule.taker_only is not True
        or schedule.rate is None
        or schedule.rate <= 0
    ):
        raise ValueError("Missing or unsupported fee schedule")
    return schedule.rate


class PolymarketBooks:
    def __init__(self, client):
        self.client = client

    def snapshot(self, game: Game, condition: str, team: str) -> Book:
        market = self.client.get_market(slug=game.slug)
        state = market.state
        trading = market.trading
        if (
            market.slug != game.slug
            or market.condition_id != condition
            or not market.sports
            or market.sports.sports_market_type != "moneyline"
            or not state.active
            or state.closed is not False
            or state.archived
            or not state.enable_order_book
            or not state.accepting_orders
            or trading.seconds_delay
            or trading.taker_delay_ms
        ):
            raise ValueError("Market changed, delayed or unavailable")
        if (
            market.sports.game_start_time
            and market.sports.game_start_time != game.start
        ):
            raise ValueError("Market and schedule start times disagree")
        outcomes = {
            team_code(o.label): o for o in (market.outcomes.yes, market.outcomes.no)
        }
        if set(outcomes) != {game.away, game.home} or team not in outcomes:
            raise ValueError("Outcome mismatch")
        outcome = outcomes[team]
        asset = outcome.position_id or outcome.token_id
        if not asset:
            raise ValueError("Missing outcome asset ID")
        rate = taker_rate(trading)
        raw = self.client.get_order_book(asset_id=asset)
        if (
            raw.condition_id != condition
            or raw.asset_id != asset
            or raw.min_order_size != trading.minimum_order_size
            or raw.tick_size != trading.minimum_tick_size
        ):
            raise ValueError("Inconsistent order book identity or trading rules")

        def levels(rows, reverse):
            return tuple(
                Level(x.price, x.size)
                for x in sorted(rows, key=lambda x: x.price, reverse=reverse)
            )

        return Book(
            condition,
            asset,
            team,
            raw.timestamp,
            raw.tick_size,
            raw.min_order_size,
            rate,
            levels(raw.bids, True),
            levels(raw.asks, False),
        )
