import argparse
import logging
import os
from contextlib import ExitStack
from datetime import datetime
from pathlib import Path

import requests
from dotenv import load_dotenv

from .config import DB, ROOT, ExecutionConfig
from .domain.game import EASTERN
from .execution.dispatcher import Dispatcher
from .execution.paper import PaperExecutor
from .execution.realistic_paper import RealisticExecutor
from .pipeline import COMMAND_ERRORS, DATA_ERRORS, run, settle, settle_predictions
from .prediction.analyzer import Analyzer
from .prediction.preflight import check_provider
from .providers import espn
from .providers.polymarket import gamma
from .providers.polymarket.clob import PolymarketBooks
from .reporting.forecasts import show_forecasts
from .reporting.performance import report_accounts, show_account
from .scheduler import schedule
from .storage.database import prediction_path, read_store, realistic_path, signal_path
from .storage.orders import BookAccount, open_realistic
from .storage.positions import Ledger, open_ledger
from .storage.predictions import PredictionStore, open_predictions
from .storage.signals import SignalStore, open_signals
from .strategy.costs import taker_fee

log = logging.getLogger(__name__)


def inspect_books(http, day):
    """Verify fee and depth inputs without a model call or ledger writes."""
    from decimal import Decimal

    from polymarket import PolymarketError, PublicClient

    failures = 0
    count = 0
    with PublicClient() as client:
        source = PolymarketBooks(client)
        for game in espn.schedule(http, day):
            if game.start <= datetime.now(EASTERN):
                continue
            market = gamma.quote(http, game)
            if not market:
                continue
            for team in (game.away, game.home):
                try:
                    book = source.snapshot(game, market.condition, team)
                    if not book.asks or not book.bids:
                        raise ValueError("Empty order book")
                    ask = book.asks[0]
                    bid = book.bids[0]
                    log.info(
                        "%s | Bid %s x %s | Ask %s x %s | Taker rate %s | Fee at ask for 100 shares %s | Book %s",
                        team,
                        bid.price,
                        bid.size,
                        ask.price,
                        ask.size,
                        book.rate,
                        taker_fee(Decimal(100), ask.price, book.rate),
                        book.timestamp.isoformat(),
                    )
                    count += 1
                except (*DATA_ERRORS, PolymarketError) as exc:
                    failures += 1
                    log.error("%s | Book unavailable: %s", team, exc)
    log.info("Books: %d | Errors: %d", count, failures)
    return 1 if failures else (0 if count else 2)


def execute(command, path, config, analyzer=None):
    if command != "scan" and path.resolve() in {
        DB.with_name(f).resolve()
        for f in ("signals.db", "realistic.db", "predictions.db")
    }:
        raise ValueError("Choose a separate paper ledger path")
    forecasts = prediction_path(path)
    evaluating = command in ("run", "reprice")
    if command == "reprice" and not forecasts.exists():
        log.warning("No prediction database. Run analysis first.")
        return 2
    with ExitStack() as stack:
        if command in ("status", "report"):
            accounts = {}
            if config.paper:
                accounts[Ledger.name] = stack.enter_context(read_store(path, Ledger))
            if config.realistic:
                accounts[BookAccount.name] = stack.enter_context(
                    read_store(realistic_path(path), BookAccount)
                )
            store = (
                stack.enter_context(read_store(signal_path(path), SignalStore))
                if command == "report"
                else None
            )
            if command == "report":
                history = stack.enter_context(read_store(forecasts, PredictionStore))
                if history:
                    show_forecasts(history)
            return report_accounts(accounts, store, detailed=command == "report")
        http = stack.enter_context(requests.Session())
        day = datetime.now(EASTERN).date()
        if command == "scan":
            return run(http, day)
        ledgers = []
        executors = []
        for enabled, target, opener in (
            (config.paper, path, open_ledger),
            (config.realistic, realistic_path(path), open_realistic),
        ):
            if not enabled or (
                not evaluating and not target.exists() and str(target) != ":memory:"
            ):
                continue
            ledger = stack.enter_context(opener(target, config.initial_cash))
            ledgers.append(ledger)
            if evaluating:
                if opener is open_ledger:
                    executors.append(PaperExecutor(ledger, config.risk))
                else:
                    from polymarket import PublicClient

                    source = PolymarketBooks(stack.enter_context(PublicClient()))
                    executors.append(
                        RealisticExecutor(ledger, source, config.risk, config.limits)
                    )
        result = 0
        if evaluating:
            store = stack.enter_context(open_signals(signal_path(path)))
            predictions = stack.enter_context(open_predictions(forecasts))
            log.info(
                "Execution: %s", ", ".join(e.name for e in executors) or "analysis only"
            )
            result = run(
                http,
                day,
                Dispatcher(store, tuple(executors)),
                analyzer if command == "run" else None,
                os.getenv("CTG_SESSION_ID", ""),
                predictions=predictions,
                ttl_minutes=config.forecast.ttl_minutes,
            )
        if command == "settle" and forecasts.exists():
            predictions = stack.enter_context(open_predictions(forecasts))
            result |= settle_predictions(http, predictions)
        for ledger in ledgers:
            if command == "settle":
                result |= settle(http, ledger)
            show_account(ledger)
        if not ledgers and not evaluating:
            log.info("No enabled paper accounts found.")
        return result


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Scan NBA markets and run paper trades. All times are US Eastern."
    )
    commands = parser.add_subparsers(dest="command")
    commands.add_parser("scan", help="Show upcoming games and market prices (default)")
    commands.add_parser(
        "books", help="Inspect public CLOB depth and market fees without inference"
    )
    check = commands.add_parser(
        "check", help="Validate settings and game data without writing trades"
    )
    check.add_argument(
        "--probe",
        action="store_true",
        help="Send one potentially billable model request for the first eligible game",
    )
    for name, help_text in [
        ("run", "Forecast from basketball data and evaluate current prices"),
        (
            "reprice",
            "Recheck prices with valid saved forecasts only, without model calls",
        ),
        ("report", "Show signal decisions, execution results and settled paper ROI"),
        ("settle", "Settle paper positions using closed markets"),
        ("status", "Show the paper account balance and P&L"),
        ("schedule", "Run daily analysis and enabled settlement jobs"),
    ]:
        sub = commands.add_parser(name, help=help_text)
        sub.add_argument(
            "--db",
            type=Path,
            default=DB,
            help="SQLite paper ledger path (default: %(default)s)",
        )
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    try:
        analyzer = None
        if args.command == "books":
            with requests.Session() as http:
                return inspect_books(http, datetime.now(EASTERN).date())
        if args.command in (None, "scan"):
            return execute("scan", DB, None)
        load_dotenv(ROOT / ".env")
        config = ExecutionConfig.from_env()
        if args.command in ("run", "schedule", "check"):
            analyzer = Analyzer.configured()
        if args.command == "check":
            log.info("Configured model: %s | No ledger writes", analyzer.model)
            with requests.Session() as http:
                try:
                    available = check_provider(http, analyzer.config)
                except DATA_ERRORS as exc:
                    log.error("Provider check failed: %s", exc)
                    available = False
                result = run(
                    http,
                    datetime.now(EASTERN).date(),
                    analyzer=analyzer,
                    cookie=os.getenv("CTG_SESSION_ID", ""),
                    check=True,
                    probe=args.probe and available,
                )
                return result if available else 1
        path = getattr(args, "db", DB)
        if args.command == "schedule":
            return schedule(
                lambda job: execute(job, path, config, analyzer), config.forecast
            )
        return execute(args.command, path, config, analyzer)
    except COMMAND_ERRORS as exc:
        log.error("%s", exc)
        return 1
    except KeyboardInterrupt:
        return 130
