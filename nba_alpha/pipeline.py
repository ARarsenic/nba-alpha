import logging
import sqlite3
from datetime import UTC, datetime
from decimal import InvalidOperation

import requests

from .domain.game import EASTERN
from .domain.prediction import validate_blind
from .execution.dispatcher import Dispatcher
from .intelligence.collector import Intelligence
from .intelligence.validator import validate_report
from .prediction.service import forecast
from .providers import espn
from .providers.polymarket import gamma
from .strategy.engine import evaluate_signal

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
    predictions=None,
    ttl_minutes=240,
    check=False,
    probe=False,
):
    reports = None
    failures = 0
    count = 0
    ready = 0
    attempted = False
    seen = set()
    for game in espn.schedule(http, day):
        if game.game_id in seen:
            continue
        seen.add(game.game_id)
        if game.start <= datetime.now(EASTERN):
            continue
        if dispatcher and not dispatcher.needs_analysis(game.game_id):
            continue
        if dispatcher and analyzer is None and not predictions.latest(game.game_id):
            continue
        count += 1
        try:
            market = gamma.quote(http, game)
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
            if not dispatcher and not check:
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
                home, away = validate_blind(analyzer.predict(http, game, report))
                log.info(
                    "%s | Model probe succeeded | %s %.2f%% | %s %.2f%%",
                    game.name,
                    game.home,
                    home * 100,
                    game.away,
                    away * 100,
                )
                continue
            prediction = forecast(
                http, analyzer, predictions, game, market.condition, report, ttl_minutes
            )
            if prediction is None:
                continue
            # Refresh only after the independent forecast has been persisted.
            current = gamma.quote(http, game)
            if not current or current.condition != market.condition:
                log.warning(
                    "%s | Market unavailable or changed after inference", game.name
                )
                continue
            if datetime.now(UTC) >= prediction.expires_at:
                log.warning("%s | Prediction expired before evaluation", game.name)
                continue
            log.info(
                "%s | Updated prices | %s %.4f | %s %.4f",
                game.name,
                game.home,
                current.prices[game.home],
                game.away,
                current.prices[game.away],
            )
            signal = evaluate_signal(
                game,
                current,
                prediction.model,
                prediction.response,
                prediction_id=prediction.prediction_id,
                expires_at=prediction.expires_at,
            )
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


def settle_predictions(http, store):
    failures = 0
    seen = set()
    for row in store.pending(datetime.now(UTC)):
        condition = row["condition"]
        if condition in seen:
            continue
        seen.add(condition)
        try:
            winner = gamma.winner(http, condition, row["home"], row["away"])
            if winner:
                store.resolve(condition, winner)
        except DATA_ERRORS as exc:
            log.error("%s | Forecast settlement deferred: %s", condition, exc)
            failures += 1
    return int(bool(failures))


def settle(http, ledger):
    failures = 0
    for row in ledger.pending():
        try:
            winner = gamma.winner(http, row["condition"], row["team"], row["opponent"])
            if winner:
                pnl = ledger.settle(row, winner)
                if pnl is not None:
                    log.info(
                        "%s %s | %s P&L %+.6f",
                        row["day"],
                        row["team"],
                        ledger.name,
                        pnl / ledger.scale,
                    )
        except DATA_ERRORS as exc:
            log.error("%s | Settlement deferred: %s", row["game_id"], exc)
            failures += 1
    return int(bool(failures))


COMMAND_ERRORS = (*DATA_ERRORS, sqlite3.Error, OSError)
