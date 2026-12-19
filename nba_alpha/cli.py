import argparse
import logging
import os
import sqlite3
import time
from contextlib import ExitStack
from datetime import datetime, timedelta
from pathlib import Path

import requests
from dotenv import load_dotenv

from .analyzer import Analyzer
from .domain import EASTERN
from .execution import Dispatcher, ExecutionConfig, PaperExecutor
from .ledger import open_ledger
from .pipeline import DATA_ERRORS, run, settle
from .preflight import check_provider
from .signals import open_signals

ROOT = Path(__file__).resolve().parents[1]
DB = ROOT / "data" / "simulation.db"
log = logging.getLogger(__name__)


def signal_path(path: Path):
    if str(path) == ":memory:":
        return path
    if path.resolve() == DB.resolve():
        return DB.with_name("signals.db")
    return path.with_name(path.name + ".signals.db")


def show_account(ledger):
    stats = ledger.summary()
    log.info(
        "Paper account | Cash %.2f | Reserved %.2f | Realized P&L %+.2f | Pending %d/%d",
        stats["cash"] / 100,
        stats["reserved"] / 100,
        stats["pnl"] / 100,
        stats["pending"],
        stats["total"],
    )


def show_report(store, ledger):
    decisions, executions = store.report()
    log.info("Signals: %d | Decisions: %s", sum(decisions.values()), decisions)
    for item in executions:
        log.info("%s | %s: %d", item["executor"], item["outcome"], item["count"])
    if ledger is not None:
        stats = ledger.performance()
        roi = f"{stats['pnl'] / stats['volume']:.2%}" if stats["volume"] else "n/a"
        log.info(
            "Paper | Settled: %d | Wins: %d | Settled stakes: %.2f | ROI: %s",
            stats["settled"],
            stats["wins"],
            stats["volume"] / 100,
            roi,
        )


def execute(command, path, config, analyzer=None):
    if command != "scan" and path.resolve() == DB.with_name("signals.db").resolve():
        raise ValueError("The shared signals database cannot be used as a paper ledger")
    with ExitStack() as stack:
        http = stack.enter_context(requests.Session())
        day = datetime.now(EASTERN).date()
        if command == "scan":
            return run(http, day)
        if command == "settle" and not config.paper:
            log.info("Paper execution disabled. Nothing to settle.")
            return 0
        ledger = None
        if config.paper and (
            command == "run" or path.exists() or str(path) == ":memory:"
        ):
            ledger = stack.enter_context(open_ledger(path, config.initial_cash))
        if command in ("run", "report"):
            store = stack.enter_context(open_signals(signal_path(path)))
        result = 0
        if command == "run":
            executors = (PaperExecutor(ledger, config.risk),) if ledger else ()
            log.info("Execution: %s", "paper" if ledger else "analysis only")
            result = run(
                http,
                day,
                Dispatcher(store, executors),
                analyzer,
                os.getenv("CTG_SESSION_ID", ""),
            )
        elif command == "report":
            show_report(store, ledger)
        elif command == "settle" and ledger:
            result = settle(http, ledger)
        if ledger:
            show_account(ledger)
        elif command in ("status", "settle", "report"):
            log.info(
                "No paper ledger found."
                if config.paper
                else "Paper execution disabled."
            )
        return result


def next_job(now):
    # Compute local wall times daily so DST changes do not shift future jobs.
    for hour, command in [(2, "settle"), (14, "run")]:
        when = now.replace(hour=hour, minute=0, second=0, microsecond=0)
        if when.timestamp() > now.timestamp():
            return when, command
    return (now + timedelta(days=1)).replace(
        hour=2, minute=0, second=0, microsecond=0
    ), "settle"


ERRORS = (*DATA_ERRORS, sqlite3.Error, OSError)


def schedule(path, config, analyzer):
    while True:
        when, command = next_job(datetime.now(EASTERN))
        log.info(
            "Next job: %s at %s",
            command,
            datetime.fromtimestamp(when.timestamp(), EASTERN),
        )
        while (remaining := when.timestamp() - time.time()) > 0:
            time.sleep(min(60, remaining))
        try:
            if execute(command, path, config, analyzer):
                log.warning("%s completed with errors", command)
        except ERRORS as exc:
            log.error("%s failed: %s", command, exc)


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Scan NBA markets and run paper trades. All times are US Eastern."
    )
    commands = parser.add_subparsers(dest="command")
    commands.add_parser("scan", help="Show upcoming games and market prices (default)")
    check = commands.add_parser(
        "check", help="Validate settings and game data without writing trades"
    )
    check.add_argument(
        "--probe",
        action="store_true",
        help="Send one potentially billable model request for the first eligible game",
    )
    for name, help_text in [
        ("run", "Save model signals and dispatch them to enabled executors"),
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
    try:
        analyzer = None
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
            return schedule(path, config, analyzer)
        return execute(args.command, path, config, analyzer)
    except ERRORS as exc:
        log.error("%s", exc)
        return 1
    except KeyboardInterrupt:
        return 130
