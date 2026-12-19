import logging
import sqlite3
from datetime import datetime
from decimal import InvalidOperation

import requests

from . import feeds
from .domain import EASTERN, Signal, decide
from .execution import Dispatcher
from .intelligence import Intelligence, validate_report

log = logging.getLogger(__name__)
DATA_ERRORS = (
    requests.RequestException,
    ValueError,
    TypeError,
    KeyError,
    IndexError,
    InvalidOperation,
)


def run(
    http,
    day,
    dispatcher: Dispatcher | None = None,
    analyzer=None,
    cookie="",
    *,
    check=False,
    probe=False,
):
    reports = None
    failures = 0
    count = 0
    ready = 0
    attempted = False
    seen = set()
    for game in feeds.schedule(http, day):
        if game.game_id in seen:
            continue
        seen.add(game.game_id)
        if game.start <= datetime.now(EASTERN) or (
            dispatcher and not dispatcher.needs_analysis(game.game_id)
        ):
            continue
        count += 1
        try:
            market = feeds.quote(http, game)
            if not market:
                log.info("%s | No matching open moneyline market", game.name)
                continue
            log.info(
                "%s %s",
                game.start.astimezone(EASTERN).strftime("%m-%d %H:%M ET"),
                " vs ".join(
                    f"{t} {market.prices[t]:.1%}" for t in (game.away, game.home)
                ),
            )
            if dispatcher is None and not check:
                continue
            if reports is None:
                reports = Intelligence(game.day, cookie)
            report = reports.for_game(game)
            validate_report(game, report, ctg_enabled=bool(cookie))
            if game.start <= datetime.now(EASTERN):
                log.info("%s | Game has started", game.name)
                continue
            ready += 1
            if check:
                if not probe or attempted:
                    continue
                attempted = True
            response = analyzer.predict(http, game, market, report)
            if check:
                decide(game, market, response)
                log.info(
                    "%s | Model probe succeeded | Action: %s",
                    game.name,
                    response["action"],
                )
                continue
            signal = Signal.evaluate(game, market, analyzer.model, response)
            if not dispatcher.dispatch(signal):
                failures += 1
        except (*DATA_ERRORS, sqlite3.Error) as exc:
            log.error("%s | Data or analysis error: %s", game.name, exc)
            failures += 1
    if check:
        log.info("Ready games: %d | Model probe attempted: %s", ready, attempted)
        if not ready:
            log.warning("No eligible games. Preflight inconclusive.")
            return 2
    log.info("%s | Games scanned: %d | Errors: %d", day, count, failures)
    return int(bool(failures))


def settle(http, ledger):
    failures = 0
    for row in ledger.pending():
        try:
            winner = feeds.winner(http, row["condition"], row["team"], row["opponent"])
            if winner:
                pnl = ledger.settle(row, winner)
                if pnl is not None:
                    log.info(
                        "%s %s | Paper P&L %+.2f", row["day"], row["team"], pnl / 100
                    )
        except DATA_ERRORS as exc:
            log.error("%s | Settlement deferred: %s", row["game_id"], exc)
            failures += 1
    return int(bool(failures))
