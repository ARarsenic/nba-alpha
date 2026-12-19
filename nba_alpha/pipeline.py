import logging
from datetime import datetime
from decimal import InvalidOperation

import requests

from . import feeds
from .domain import EASTERN, decide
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


def run(http, day, ledger=None, analyzer=None, cookie="", *, check=False, probe=False):
    reports = None
    failures = 0
    count = 0
    ready = 0
    attempted = False
    for game in feeds.schedule(http, day):
        if game.start <= datetime.now(EASTERN) or (
            ledger and ledger.exists(game.game_id)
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
            if ledger is None and not check:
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
            pick = decide(game, market, response)
            if check:
                log.info(
                    "%s | Model probe succeeded | Action: %s",
                    game.name,
                    response["action"],
                )
                continue
            if not pick or game.start <= datetime.now(EASTERN):
                log.info(
                    "%s | Skipped | Model note: %s",
                    game.name,
                    response.get("reason", ""),
                )
                continue
            stake = ledger.record(game, market, pick, analyzer.model)
            if stake:
                log.info(
                    "Paper buy | %s %.2f @ %s | Model probability %.1f%% | %s",
                    pick.team,
                    stake / 100,
                    pick.price,
                    pick.probability * 100,
                    pick.reason,
                )
            else:
                log.info(
                    "%s | Position already recorded or insufficient cash", game.name
                )
        except DATA_ERRORS as exc:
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
