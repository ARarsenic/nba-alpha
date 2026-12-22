import json
import os
import sqlite3
import unittest
from contextlib import closing
from dataclasses import replace
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from nba_alpha import pipeline
from nba_alpha.cli import main
from nba_alpha.config import ExecutionConfig
from nba_alpha.execution.dispatcher import Dispatcher
from nba_alpha.execution.paper import PaperExecutor
from nba_alpha.risk.manager import PaperRisk
from nba_alpha.storage.database import signal_path
from nba_alpha.storage.positions import open_ledger
from nba_alpha.storage.predictions import open_predictions
from nba_alpha.storage.signals import open_signals
from nba_alpha.strategy.engine import evaluate_signal
from tests.test_app import DAY, GAME, MARKET, MODEL, ROW, fake_http

REPORT = {
    "injuries": {"LAL": [], "DEN": []},
    "lineups": {"LAL": list("ABCDE"), "DEN": list("FGHIJ")},
}


class ExecutionTests(unittest.TestCase):
    def setUp(self):
        self.store = self.enterContext(open_signals(Path(":memory:")))
        self.ledger = self.enterContext(open_ledger(Path(":memory:")))
        self.paper = PaperExecutor(self.ledger, PaperRisk())
        self.signal = evaluate_signal(GAME, MARKET, "fixture", MODEL)

    @patch("nba_alpha.pipeline.espn.schedule", return_value=[GAME, GAME])
    @patch("nba_alpha.pipeline.Intelligence")
    def test_shared_prediction_and_failure_isolation(self, reports, schedule):
        reports.return_value.for_game.return_value = REPORT
        broken = Mock()
        broken.name = "broken"
        broken.has_position.return_value = False
        broken.execute.side_effect = RuntimeError("test error")
        from nba_alpha.prediction.llm import LLMConfig

        analyzer = Mock(model="fixture", config=LLMConfig("fixture", "test"))
        analyzer.predict.return_value = MODEL
        dispatcher = Dispatcher(self.store, (broken, self.paper))
        with self.assertLogs("nba_alpha.execution", level="ERROR"):
            self.assertEqual(
                pipeline.run(
                    fake_http(ROW),
                    DAY,
                    dispatcher,
                    analyzer,
                    predictions=self.enterContext(open_predictions(Path(":memory:"))),
                ),
                1,
            )
        analyzer.predict.assert_called_once()
        signal = broken.execute.call_args.args[0]
        self.assertEqual(self.ledger.pending()[0]["signal_id"], signal.signal_id)
        self.assertEqual(
            [row["outcome"] for row in self.store.report()[1]], ["ERROR", "FILLED"]
        )

    def test_skipped_signals_saved_without_execution(self):
        dispatcher = Dispatcher(self.store, (self.paper,))
        for change in [
            {"data_quality": "LOW"},
            {"home_probability": 0.6, "away_probability": 0.4},
        ]:
            dispatcher.dispatch(
                evaluate_signal(GAME, MARKET, "fixture", MODEL | change)
            )
        self.assertEqual(
            self.store.report(),
            ({"LOW_DATA_QUALITY": 1, "BELOW_EDGE": 1}, []),
        )
        self.assertFalse(self.ledger.pending())
        saved = self.store.db.execute(
            "SELECT response_json FROM signals WHERE decision='LOW_DATA_QUALITY'"
        ).fetchone()
        self.assertEqual(json.loads(saved[0])["data_quality"], "LOW")

    def test_risk_and_expiry(self):
        self.assertEqual(PaperRisk(Decimal("0.25"), 400, 200).size(1001), 250)
        self.assertEqual(PaperRisk(Decimal("0.25"), 400, 200).size(2000), 400)
        self.paper.risk = PaperRisk(Decimal("0.001"))
        self.assertEqual(self.paper.execute(self.signal), "RISK_REJECTED")
        expired = replace(GAME, start=datetime(2000, 1, 1, tzinfo=UTC))
        self.assertEqual(
            self.paper.execute(replace(self.signal, game=expired)), "EXPIRED"
        )
        self.assertFalse(self.ledger.pending())

    def test_save_before_execution(self):
        with (
            patch.object(self.store, "save", side_effect=sqlite3.OperationalError),
            self.assertRaises(sqlite3.Error),
        ):
            Dispatcher(self.store, (self.paper,)).dispatch(self.signal)
        self.assertFalse(self.ledger.pending())

    def test_invalid_execution_settings(self):
        for key, value in [
            ("LIVE_ENABLED", "true"),
            ("PAPER_ENABLED", "maybe"),
            ("PAPER_POSITION_RATIO", "1.1"),
            ("PAPER_INITIAL_BALANCE", "1.005"),
            ("PAPER_MIN_ORDER_SIZE", "51"),
            ("PAPER_MAX_ORDER_SIZE", "NaN"),
        ]:
            with (
                patch.dict(os.environ, {key: value}, clear=True),
                self.assertRaises(ValueError),
            ):
                ExecutionConfig.from_env()

    def test_migrate_existing_positions(self):
        path = Path(self.enterContext(TemporaryDirectory())) / "old.db"
        with closing(sqlite3.connect(path)) as db, db:
            db.execute(
                "CREATE TABLE positions(game_id TEXT PRIMARY KEY,stake INTEGER,pnl INTEGER)"
            )
            db.execute("INSERT INTO positions VALUES ('old',500,NULL)")
        with open_ledger(path, 20000) as ledger:
            self.assertEqual(ledger.summary()["cash"], 99500)
            self.assertIsNone(ledger.pending()[0]["signal_id"])


class CommandTests(unittest.TestCase):
    def setUp(self):
        self.path = Path(self.enterContext(TemporaryDirectory())) / "demo.db"
        self.enterContext(patch("nba_alpha.cli.load_dotenv"))
        self.enterContext(
            patch.dict(
                os.environ,
                {
                    "LLM_MODEL": "fixture",
                    "LLM_API_KEY": "test",
                    "PAPER_INITIAL_BALANCE": "120.50",
                    "REALISTIC_ENABLED": "false",
                },
                clear=True,
            )
        )
        self.enterContext(
            patch("nba_alpha.pipeline.espn.schedule", return_value=[GAME])
        )
        self.enterContext(patch("nba_alpha.pipeline.gamma.quote", return_value=MARKET))
        self.enterContext(
            patch("nba_alpha.pipeline.Intelligence")
        ).return_value.for_game.return_value = REPORT
        self.predict = self.enterContext(
            patch("nba_alpha.prediction.analyzer.Analyzer.predict", return_value=MODEL)
        )

    def command(self, name):
        return main([name, "--db", str(self.path)])

    def test_analysis_only(self):
        os.environ["PAPER_ENABLED"] = "false"
        self.assertEqual(self.command("run"), 0)
        self.assertFalse(self.path.exists())
        with open_signals(signal_path(self.path)) as store:
            self.assertEqual(store.report(), ({"BUY": 1}, []))

    def test_live_rejected_before_analysis(self):
        os.environ["LIVE_ENABLED"] = "true"
        with self.assertLogs(level="ERROR"):
            self.assertEqual(self.command("run"), 1)
        self.predict.assert_not_called()
        self.assertFalse(self.path.exists())
        self.assertFalse(signal_path(self.path).exists())

    @patch("nba_alpha.cli.PolymarketBooks.snapshot")
    def test_dual_accounts_and_paired_costs(self, snapshot):
        from nba_alpha.domain.market import Book, Level

        os.environ["REALISTIC_ENABLED"] = "true"
        self.predict.return_value = MODEL | {
            "away_probability": 0.6,
            "home_probability": 0.4,
        }
        snapshot.return_value = Book(
            MARKET.condition,
            "asset",
            "LAL",
            datetime.now(UTC),
            Decimal(".01"),
            Decimal(5),
            Decimal(".05"),
            (Level(Decimal(".40"), Decimal(5000)),),
            (Level(Decimal(".41"), Decimal(5000)),),
        )
        self.assertEqual(self.command("run"), 0)
        self.assertEqual(self.command("run"), 0)
        snapshot.assert_called_once()
        self.predict.assert_called_once()
        with patch("nba_alpha.pipeline.gamma.winner", return_value="LAL"):
            self.assertEqual(self.command("settle"), 0)
        with self.assertLogs("nba_alpha.reporting", level="INFO") as output:
            self.assertEqual(self.command("report"), 0)
        text = " ".join(output.output)
        self.assertIn("Matched signals: 1", text)
        self.assertIn("Price difference +0.285400", text)
        self.assertIn("Taker fees 0.34519", text)
        self.assertIn("Extra cost +0.630590", text)

    def test_run_settle_report(self):
        self.assertEqual(self.command("run"), 0)
        os.environ["PAPER_INITIAL_BALANCE"] = "5000"
        self.assertEqual(self.command("run"), 0)
        self.predict.assert_called_once()
        with open_ledger(self.path) as ledger:
            self.assertEqual(ledger.summary()["cash"], 10845)
        with patch("nba_alpha.pipeline.gamma.winner", return_value="LAL"):
            self.assertEqual(self.command("settle"), 0)
        with self.assertLogs("nba_alpha.reporting", level="INFO") as output:
            self.assertEqual(self.command("report"), 0)
        self.assertIn("ROI: 150.04%", " ".join(output.output))
