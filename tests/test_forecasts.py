import json
import os
import unittest
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from nba_alpha.cli import main
from nba_alpha.config import ForecastConfig
from nba_alpha.domain.game import EASTERN
from nba_alpha.domain.market import Market
from nba_alpha.domain.prediction import validate_blind
from nba_alpha.prediction.analyzer import Analyzer
from nba_alpha.prediction.llm import LLMConfig
from nba_alpha.prediction.service import forecast
from nba_alpha.reporting.forecasts import scores
from nba_alpha.scheduler import next_job
from nba_alpha.storage.database import prediction_path, realistic_path, signal_path
from nba_alpha.storage.orders import open_realistic
from nba_alpha.storage.positions import open_ledger
from nba_alpha.storage.predictions import open_predictions
from nba_alpha.storage.signals import open_signals
from nba_alpha.strategy.engine import decide
from tests.test_app import GAME, MARKET, MODEL
from tests.test_execution import REPORT
from tests.test_realistic import snapshot


class ForecastTests(unittest.TestCase):
    def test_blind_request_does_not_contain_market_or_strategy(self):
        http = Mock()
        http.post.return_value.json.return_value = {
            "choices": [{"message": {"content": json.dumps(MODEL)}}]
        }
        analyzer = Analyzer(LLMConfig("test", "fixture"))
        result = analyzer.predict(
            http,
            GAME,
            REPORT | {"prices": {"DEN": 0.51}, "fees": 5, "odds": {}, "positions": [1]},
        )
        self.assertEqual(result, MODEL)
        user = http.post.call_args.kwargs["json"]["messages"]
        payload = json.loads(user[1]["content"])
        self.assertEqual(set(payload), {"home", "away", "start", "reports"})
        self.assertEqual(payload["reports"], REPORT)
        for text in [
            "polymarket",
            "price",
            "odds",
            "buy",
            "skip",
            "0.05",
            "fee",
            "stake",
        ]:
            self.assertNotIn(text, user[0]["content"].lower())

    def test_validation_and_side_selection(self):
        for change in [
            {"action": "BUY"},
            {"data_quality": "OK"},
            {"key_factors": "yes"},
            {"confidence": None},
            {"reasoning": " "},
            {"away_probability": False},
            {"uncertainty_factors": [None]},
        ]:
            with self.assertRaises(ValueError):
                validate_blind(MODEL | change)
        self.assertEqual(decide(GAME, MARKET, MODEL).team, GAME.away)
        changed = Market("abc", {"LAL": Decimal(".55"), "DEN": Decimal(".45")})
        self.assertEqual(decide(GAME, changed, MODEL).team, GAME.home)

    def test_schedule_windows(self):
        now = datetime(2026, 12, 19, 14, 1, tzinfo=EASTERN)
        self.assertEqual(next_job(now, 15), (now.replace(minute=15), "reprice"))
        self.assertEqual(next_job(now.replace(hour=23, minute=50), 15)[1], "settle")
        self.assertEqual(next_job(now, 0)[1], "settle")
        for change in [{"ttl_minutes": 0}, {"reprice_minutes": -1}]:
            with self.assertRaises(ValueError):
                ForecastConfig(**change)

    def test_fingerprint_and_ttl(self):
        store = self.enterContext(open_predictions(Path(":memory:")))
        analyzer = Mock(model="fixture", config=LLMConfig("fixture", "secret"))
        analyzer.predict.return_value = MODEL

        def predict(model=analyzer, game=GAME, condition="abc"):
            return forecast(None, model, store, game, condition, REPORT, 60)

        initial = predict()
        self.assertEqual(initial, predict())
        self.assertEqual(initial, predict(None))
        self.assertNotIn("secret", store.latest(GAME.game_id)["profile"])
        analyzer.config = replace(analyzer.config, temperature=0.8)
        updated = predict()
        self.assertNotEqual(initial.prediction_id, updated.prediction_id)
        self.assertIsNone(predict(None, condition="other"))
        self.assertIsNone(predict(None))
        updated = predict()
        with patch("nba_alpha.prediction.service.datetime", wraps=datetime) as clock:
            clock.now.return_value = updated.expires_at
            self.assertIsNone(predict(None))
        imminent = replace(GAME, start=datetime.now(UTC) + timedelta(minutes=2))
        self.assertEqual(predict(game=imminent).expires_at, imminent.start)
        self.assertEqual(analyzer.predict.call_count, 4)


class PredictionFlowTests(unittest.TestCase):
    def setUp(self):
        self.db = Path(self.enterContext(TemporaryDirectory())) / "experiment.db"
        self.enterContext(patch("nba_alpha.cli.load_dotenv"))
        self.enterContext(
            patch.dict(
                os.environ,
                {
                    "LLM_MODEL": "fixture",
                    "LLM_API_KEY": "secret",
                    "REALISTIC_ENABLED": "false",
                },
                clear=True,
            )
        )
        self.enterContext(
            patch("nba_alpha.pipeline.espn.schedule", return_value=[GAME])
        )
        self.quote = self.enterContext(
            patch("nba_alpha.pipeline.gamma.quote", return_value=MARKET)
        )
        self.intel = self.enterContext(
            patch("nba_alpha.pipeline.Intelligence")
        ).return_value
        self.intel.for_game.return_value = REPORT
        self.predict = self.enterContext(
            patch.object(Analyzer, "predict", return_value=MODEL)
        )
        self.neutral = Market("abc", {"LAL": Decimal(".46"), "DEN": Decimal(".54")})

    def command(self, cmd):
        return main([cmd, "--db", str(self.db)])

    @patch("polymarket.PublicClient")
    @patch("nba_alpha.cli.PolymarketBooks.snapshot")
    def test_wait_reprice_fill_and_settle_both(self, book, client):
        os.environ["REALISTIC_ENABLED"] = "true"
        book.side_effect = lambda *args: snapshot()
        self.predict.return_value = MODEL | {
            "home_probability": 0.52,
            "away_probability": 0.48,
        }
        self.quote.return_value = self.neutral
        self.assertEqual(self.command("run"), 0)
        self.assertEqual(self.command("run"), 0)
        book.assert_not_called()
        self.quote.return_value = MARKET
        os.environ.clear()
        self.assertEqual(self.command("reprice"), 0)
        self.assertEqual(self.command("reprice"), 0)
        book.assert_called_once()
        self.predict.assert_called_once()
        with open_predictions(prediction_path(self.db)) as predictions:
            row = predictions.latest(GAME.game_id)
            self.assertNotIn("prices", json.loads(row["input_json"]))
            self.assertEqual(len(list(predictions.history())), 1)
        with open_signals(signal_path(self.db)) as signals:
            rows = signals.db.execute("SELECT * FROM signals").fetchall()
            self.assertEqual(
                [r["decision"] for r in rows], ["BELOW_EDGE", "BELOW_EDGE", "BUY"]
            )
            self.assertEqual({r["prediction_id"] for r in rows}, {row["prediction_id"]})
            self.assertEqual(rows[-1]["selected_team"], "LAL")
        with open_realistic(realistic_path(self.db), 100000) as ledger:
            self.assertGreater(ledger.pending()[0]["fee"], 0)
        with (
            patch("nba_alpha.pipeline.datetime", wraps=datetime) as clock,
            patch("nba_alpha.pipeline.gamma.winner", return_value="LAL"),
        ):
            clock.now.return_value = GAME.start + timedelta(hours=4)
            self.assertEqual(self.command("settle"), 0)
        with self.assertLogs("nba_alpha.reporting", level="INFO") as logs:
            self.assertEqual(self.command("report"), 0)
        output = " ".join(logs.output)
        self.assertIn("Brier 0.270400", output)
        self.assertIn("Matched signals: 1", output)
        self.assertIn("Net P&L", output)

    def test_no_predictions_or_stale_evidence(self):
        self.assertEqual(self.command("reprice"), 2)
        self.quote.return_value = self.neutral
        self.assertEqual(self.command("run"), 0)
        self.intel.for_game.return_value = REPORT | {
            "injuries": {"DEN": [], "LAL": [{"player": "P", "status": "Out"}]}
        }
        self.quote.return_value = MARKET
        self.assertEqual(self.command("reprice"), 0)
        self.predict.assert_called_once()
        with open_ledger(self.db) as ledger:
            self.assertEqual(ledger.pending(), [])
        self.assertEqual(self.command("run"), 0)
        self.assertEqual(self.predict.call_count, 2)
        with open_predictions(prediction_path(self.db)) as store:
            self.assertEqual(scores(store.history())[:2], (2, 1))

    def test_quote_after_inference(self):
        self.quote.side_effect = [self.neutral, MARKET]
        self.assertEqual(self.command("run"), 0)
        with open_ledger(self.db) as ledger:
            self.assertEqual(Decimal(ledger.pending()[0]["price"]), Decimal(".4"))

    def test_untraded_game_scored_once(self):
        self.quote.return_value = self.neutral
        self.assertEqual(self.command("run"), 0)
        self.predict.return_value = MODEL | {
            "home_probability": 0.51,
            "away_probability": 0.49,
        }
        os.environ["LLM_MODEL"] = "updated"
        self.assertEqual(self.command("run"), 0)
        with (
            patch("nba_alpha.pipeline.datetime", wraps=datetime) as clock,
            patch("nba_alpha.pipeline.gamma.winner", return_value="DEN"),
        ):
            clock.now.return_value = GAME.start + timedelta(hours=4)
            self.assertEqual(self.command("settle"), 0)
        with open_predictions(prediction_path(self.db)) as store:
            total, games, scored = scores(store.history())
            self.assertEqual((total, games, len(scored)), (2, 1, 1))
            self.assertAlmostEqual(next(iter(scored.values()))[0], 0.45**2)
        with open_ledger(self.db) as ledger:
            self.assertEqual(ledger.summary()["total"], 0)
