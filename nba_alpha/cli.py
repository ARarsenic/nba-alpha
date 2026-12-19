import argparse
import logging
import os
import sqlite3
import time
from datetime import datetime, timedelta
from pathlib import Path

import requests
from dotenv import load_dotenv

from .analyzer import Analyzer
from .domain import EASTERN
from .ledger import open_ledger
from .pipeline import DATA_ERRORS, run, settle
from .preflight import check_provider

ROOT = Path(__file__).resolve().parents[1]
DB = ROOT / "data" / "simulation.db"
log = logging.getLogger(__name__)


def execute(command, path, analyzer=None):
    with requests.Session() as http:
        day = datetime.now(EASTERN).date()
        if command == "scan":
            return run(http, day)
        with open_ledger(path) as ledger:
            result = 0
            if command == "paper":
                result = run(
                    http, day, ledger, analyzer, os.getenv("CTG_SESSION_ID", "")
                )
            elif command == "settle":
                result = settle(http, ledger)
            stats = ledger.summary()
            log.info(
                "Paper account | Cash %.2f | Reserved %.2f | Realized P&L %+.2f | Pending %d/%d",
                stats["cash"] / 100,
                stats["reserved"] / 100,
                stats["pnl"] / 100,
                stats["pending"],
                stats["total"],
            )
            return result


def next_job(now):
    # Compute local wall times daily so DST changes do not shift future jobs.
    for hour, command in [(2, "settle"), (14, "paper")]:
        when = now.replace(hour=hour, minute=0, second=0, microsecond=0)
        if when.timestamp() > now.timestamp():
            return when, command
    return (now + timedelta(days=1)).replace(
        hour=2, minute=0, second=0, microsecond=0
    ), "settle"


ERRORS = (*DATA_ERRORS, sqlite3.Error, OSError)


def schedule(path, analyzer):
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
            if execute(command, path, analyzer):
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
        ("paper", "Analyze games with the configured model and record paper trades"),
        ("settle", "Settle paper positions using closed markets"),
        ("status", "Show the paper account balance and P&L"),
        ("schedule", "Run daily paper trading and settlement jobs"),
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
        if args.command in ("paper", "schedule", "check"):
            load_dotenv(ROOT / ".env")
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
            return schedule(path, analyzer)
        return execute(args.command or "scan", path, analyzer)
    except ERRORS as exc:
        log.error("%s", exc)
        return 1
    except KeyboardInterrupt:
        return 130
