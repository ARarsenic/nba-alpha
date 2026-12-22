"""Integration checks at the boundaries between packages."""

import sqlite3
import unittest
from dataclasses import replace
from datetime import timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import AsyncMock, Mock, patch

from nba_alpha.cli import execute
from nba_alpha.config import ExecutionConfig
from nba_alpha.execution.realistic_paper import RealisticExecutor
from nba_alpha.intelligence.collector import Intelligence
from nba_alpha.providers.polymarket.websocket import market_events
from nba_alpha.risk.limits import Limits
from nba_alpha.risk.manager import PaperRisk
from nba_alpha.storage.database import read_store, signal_path
from nba_alpha.storage.orders import open_realistic
from nba_alpha.storage.positions import Ledger, open_ledger
from nba_alpha.storage.signals import open_signals
from nba_alpha.strategy.engine import evaluate_signal
from tests.test_app import GAME, MARKET, MODEL
from tests.test_realistic import snapshot


class ReportingTests(unittest.TestCase):
    def setUp(self):
        self.path = Path(self.enterContext(TemporaryDirectory())) / "demo #1.db"
        self.config = ExecutionConfig()
        self.signal = evaluate_signal(GAME, MARKET, "fixture", MODEL)

    def test_empty_report_does_not_create_databases(self):
        for command in ("status", "report"):
            self.assertEqual(execute(command, self.path, self.config), 0)
        self.assertEqual(list(self.path.parent.iterdir()), [])

    def test_missing_journal_or_execution(self):
        with open_ledger(self.path) as ledger:
            ledger.record(self.signal, PaperRisk().size)
        with self.assertLogs("nba_alpha.reporting", level="WARNING") as logs:
            self.assertEqual(execute("report", self.path, self.config), 1)
        self.assertIn(self.signal.signal_id, logs.output[0])
        self.assertIn("missing FILLED outcome", logs.output[0])
        self.assertFalse(signal_path(self.path).exists())
        with (
            read_store(self.path, Ledger) as ledger,
            self.assertRaisesRegex(sqlite3.OperationalError, "readonly"),
        ):
            ledger.db.execute("UPDATE positions SET stake=10")
        with open_signals(signal_path(self.path)) as store:
            store.save(self.signal)
            store.outcome(self.signal.signal_id, "paper", "FILLED")
        self.assertEqual(execute("report", self.path, self.config), 0)

    def test_missing_order_book_ledger(self):
        with open_signals(signal_path(self.path)) as store:
            store.save(self.signal)
            store.outcome(self.signal.signal_id, "realistic", "FILLED")
        with self.assertLogs("nba_alpha.reporting", level="WARNING") as logs:
            self.assertEqual(execute("report", self.path, self.config), 1)
        self.assertIn("missing position", logs.output[0])
        self.assertIn("realistic", logs.output[0])
        self.assertEqual(
            execute("report", self.path, ExecutionConfig(realistic=False)), 0
        )

    def test_order_transaction_rolls_back_on_interruption(self):
        signal = evaluate_signal(
            GAME,
            MARKET,
            "fixture",
            MODEL | {"away_probability": 0.60, "home_probability": 0.40},
        )
        with open_realistic(self.path, 100000) as account:
            source = Mock()
            source.snapshot.return_value = snapshot()
            executor = RealisticExecutor(account, source, PaperRisk(), Limits())
            record = account.record

            def interrupted(*args):
                record(*args)
                raise RuntimeError("Interrupted before commit")

            with (
                patch.object(account, "record", side_effect=interrupted),
                self.assertRaises(RuntimeError),
            ):
                executor.execute(signal)
            self.assertFalse(account.db.in_transaction)
            self.assertEqual(account.summary()["reserved"], 0)
            self.assertEqual(executor.execute(signal), "FILLED")
            self.assertEqual(len(account.pending()), 1)


class CollectorTests(unittest.TestCase):
    @patch("nba_alpha.intelligence.collector.ctg.fetch_preview_stats")
    @patch("nba_alpha.intelligence.collector.ctg.fetch_previews")
    @patch("nba_alpha.intelligence.collector.fantasydata.fetch_lineups")
    @patch("nba_alpha.intelligence.collector.cbs.fetch_injuries")
    def test_only_matched_preview_is_fetched(
        self, injuries, lineups, previews, details
    ):
        injuries.return_value = {"LAL": [], "DEN": [], "BKN": []}
        lineups.return_value = {}
        previews.return_value = [
            {"teams": [{"team": "BKN"}, {"team": "DEN"}], "preview_url": "other"},
            {"teams": [{"team": "DEN"}, {"team": "LAL"}], "preview_url": "match"},
        ]
        details.return_value = {"transition": {"LAL": 1}}
        collector = Intelligence(GAME.day, "session")
        report = collector.for_game(GAME)
        self.assertEqual(report["injuries"], {"LAL": [], "DEN": []})
        self.assertEqual(report["transition"], {"LAL": 1})
        with self.assertRaises(ValueError):
            collector.for_game(replace(GAME, start=GAME.start + timedelta(days=1)))
        details.assert_called_once_with("match", "session")
        injuries.assert_called_once()
        lineups.assert_called_once_with(GAME.day)


class MarketStreamTests(unittest.IsolatedAsyncioTestCase):
    async def test_public_subscription_releases_handle_on_error(self):
        client = AsyncMock()
        handle = client.subscribe.return_value
        with self.assertRaises(RuntimeError):
            async with market_events(client, ["1", "1", "2"]) as stream:
                self.assertIs(stream, handle.__aenter__.return_value)
                raise RuntimeError("Consumer stopped")
        spec = client.subscribe.await_args.args[0]
        self.assertEqual(list(spec.asset_ids), ["1", "2"])
        handle.__aexit__.assert_awaited_once()
        client.close.assert_not_called()

    async def test_empty_subscription_rejected(self):
        client = AsyncMock()
        with self.assertRaises(ValueError):
            async with market_events(client, []):
                self.fail("Subscription should not open")
        client.subscribe.assert_not_called()
