import os
import unittest
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from unittest.mock import Mock, patch

import requests

from nba_alpha import pipeline
from nba_alpha.cli import main
from nba_alpha.domain.game import EASTERN, Game
from nba_alpha.execution.dispatcher import Dispatcher
from nba_alpha.execution.paper import PaperExecutor
from nba_alpha.prediction.analyzer import Analyzer
from nba_alpha.prediction.llm import LLMConfig
from nba_alpha.providers import espn
from nba_alpha.providers.polymarket import gamma
from nba_alpha.providers.teams import team_code
from nba_alpha.risk.manager import PaperRisk
from nba_alpha.scheduler import next_job
from nba_alpha.storage.positions import open_ledger
from nba_alpha.storage.predictions import open_predictions
from nba_alpha.storage.signals import open_signals
from nba_alpha.strategy.engine import decide, evaluate_signal

GAME = Game("123", datetime.fromisoformat("2099-03-06T03:00Z"), "LAL", "DEN")
ROW = {
    "slug": GAME.slug,
    "conditionId": "abc",
    "sportsMarketType": "moneyline",
    "closed": False,
    "active": True,
    "acceptingOrders": True,
    "outcomes": '["Nuggets","Lakers"]',
    "outcomePrices": '["0.6","0.4"]',
}
MARKET = gamma.parse_market(ROW)
MODEL = {
    "data_quality": "HIGH",
    "confidence": "MEDIUM",
    "uncertainty_factors": [],
    "key_factors": ["test"],
    "away_probability": 0.45,
    "home_probability": 0.55,
    "reasoning": "test",
}
DAY = date.fromisoformat(GAME.day)


def fake_http(*rows):
    http = Mock()
    http.get.return_value.json.return_value = list(rows)
    return http


class FeedTests(unittest.TestCase):
    def test_date_and_team_order(self):
        self.assertEqual(GAME.slug, "nba-lal-den-2099-03-05")
        self.assertEqual(
            gamma.quote(fake_http(ROW), GAME).prices["LAL"], Decimal("0.4")
        )
        self.assertEqual(team_code("Golden St."), "GSW")
        self.assertEqual(team_code("Los Angeles Clippers"), "LAC")
        self.assertEqual(team_code("UTAH"), "UTA")

    def test_schedule(self):
        event = {
            "id": "123",
            "date": "2099-03-06T03:00Z",
            "status": {"type": {"name": "STATUS_SCHEDULED"}},
            "competitions": [
                {
                    "competitors": [
                        {"homeAway": "home", "team": {"abbreviation": "DEN"}},
                        {"homeAway": "away", "team": {"abbreviation": "LAL"}},
                    ]
                }
            ],
        }
        http = fake_http()
        http.get.return_value.json.return_value = {
            "events": [event, dict(event, status={"type": {"name": "STATUS_FINAL"}})]
        }
        self.assertEqual(list(espn.schedule(http, DAY)), [GAME])

    def test_reject_other_markets(self):
        for change in [
            {"slug": "another-date"},
            {"sportsMarketType": "spread"},
            {"closed": True},
            {"acceptingOrders": False},
            {"outcomes": ["Heat", "Lakers"]},
        ]:
            self.assertIsNone(gamma.quote(fake_http(ROW | change), GAME))

    def test_unresolved(self):
        for change in [
            {"closed": False},
            {"conditionId": "other"},
            {"outcomePrices": [0.5, 0.5]},
            {"outcomes": ["Heat", "Lakers"]},
        ]:
            row = ROW | {"closed": True, "outcomePrices": [1, 0]} | change
            self.assertIsNone(gamma.winner(fake_http(row), "abc", "LAL", "DEN"))

    def test_closed_filter(self):
        http = fake_http(ROW | {"closed": True, "outcomePrices": [1, 0]})
        self.assertEqual(gamma.winner(http, "abc", "LAL", "DEN"), "DEN")
        self.assertEqual(
            http.get.call_args.kwargs["params"],
            {"condition_ids": "abc", "closed": "true"},
        )


class StrategyTests(unittest.TestCase):
    def test_exact_threshold_for_second_outcome(self):
        self.assertEqual(decide(GAME, MARKET, MODEL).probability, Decimal("0.45"))
        for change in [
            {"data_quality": "LOW"},
            {"home_probability": 0.551, "away_probability": 0.449},
        ]:
            self.assertIsNone(decide(GAME, MARKET, MODEL | change))

    def test_invalid_model_response(self):
        for change in [
            {"team": "LA"},
            {"risk": "maybe"},
            {"away_probability": True},
            {"home_probability": 1.1},
            {"home_probability": float("nan")},
            {"home_probability": 0.1},
        ]:
            with self.assertRaises(ValueError):
                decide(GAME, MARKET, MODEL | change)

    @patch.dict(os.environ, {}, clear=True)
    def test_configuration(self):
        with self.assertRaises(ValueError):
            Analyzer.configured()
        with patch("nba_alpha.cli.run", return_value=0) as run:
            self.assertEqual(main([]), 0)
            self.assertEqual(len(run.call_args.args), 2)

    def test_scheduler(self):
        for hour, expected, job in [
            (1, 2, "settle"),
            (2, 14, "run"),
            (15, 2, "settle"),
        ]:
            when, name = next_job(datetime(2026, 12, 19, hour, tzinfo=EASTERN))
            self.assertEqual(
                (when.day, when.hour, name), (20 if hour == 15 else 19, expected, job)
            )


class LedgerTests(unittest.TestCase):
    def setUp(self):
        self.ledger = self.enterContext(open_ledger(Path(":memory:")))
        self.signal = evaluate_signal(GAME, MARKET, "fixture", MODEL)
        self.store = self.enterContext(open_signals(Path(":memory:")))
        self.dispatcher = Dispatcher(
            self.store, (PaperExecutor(self.ledger, PaperRisk()),)
        )

    def record(self):
        return self.ledger.record(self.signal, PaperRisk().size)

    def test_duplicate_and_win(self):
        self.assertEqual(self.record(), 5000)
        self.assertIsNone(self.record())
        self.assertEqual(self.ledger.summary()["cash"], 95000)
        row = self.ledger.pending()[0]
        self.assertEqual(self.ledger.settle(row, "LAL"), 7500)
        self.assertIsNone(self.ledger.settle(row, "DEN"))
        self.assertEqual(self.ledger.summary()["cash"], 107500)

    def test_pending_on_failure_then_loss(self):
        self.record()
        http = fake_http()
        http.get.side_effect = requests.Timeout()
        with self.assertLogs("nba_alpha.pipeline", level="ERROR"):
            self.assertEqual(pipeline.settle(http, self.ledger), 1)
        self.assertEqual(len(self.ledger.pending()), 1)
        resolved = fake_http(ROW | {"closed": True, "outcomePrices": [1, 0]})
        self.assertEqual(pipeline.settle(resolved, self.ledger), 0)
        self.assertEqual(self.ledger.summary()["pnl"], -5000)
        self.assertEqual(self.ledger.pending(), [])

    @patch("nba_alpha.pipeline.espn.schedule", return_value=[GAME])
    @patch("nba_alpha.pipeline.Intelligence")
    def test_paper_rerun(self, reports, schedule):
        reports.return_value.for_game.return_value = {
            "injuries": {"LAL": [], "DEN": []}
        }
        analyzer = Analyzer(LLMConfig("fake", "test"))
        http = fake_http(ROW)
        import json

        http.post.return_value.json.return_value = {
            "choices": [{"message": {"content": json.dumps(MODEL)}}]
        }
        for _ in range(2):
            self.assertEqual(
                pipeline.run(
                    http,
                    DAY,
                    self.dispatcher,
                    analyzer,
                    predictions=self.enterContext(open_predictions(Path(":memory:"))),
                ),
                0,
            )
        http.post.assert_called_once()
        self.assertEqual(self.ledger.summary()["pending"], 1)


class BoundaryTests(unittest.TestCase):
    @patch.dict(os.environ, {"LLM_MODEL": "fixture"}, clear=True)
    def test_default_endpoint_requires_api_key(self):
        with self.assertRaisesRegex(ValueError, "LLM_API_KEY"):
            Analyzer.configured()
        os.environ["LLM_API_KEY"] = "fixture-key"
        self.assertEqual(Analyzer.configured().config.key, "fixture-key")

    def test_dst_transition(self):
        now = datetime(2026, 3, 8, 1, 50, tzinfo=EASTERN)
        when, job = next_job(now)
        self.assertEqual(job, "settle")
        self.assertEqual(datetime.fromtimestamp(when.timestamp(), EASTERN).hour, 3)
        self.assertEqual(when.timestamp() - now.timestamp(), 600)

    @patch("nba_alpha.pipeline.espn.schedule", return_value=[GAME])
    @patch("nba_alpha.pipeline.Intelligence")
    def test_missing_evidence(self, reports, schedule):
        reports.return_value.for_game.return_value = {
            "injuries": {"LAL": None, "DEN": []},
            "lineups": {"LAL": [], "DEN": None},
        }
        analyzer = Mock()
        with (
            open_signals(Path(":memory:")) as store,
            self.assertLogs("nba_alpha.pipeline", level="WARNING"),
        ):
            self.assertEqual(
                pipeline.run(fake_http(ROW), DAY, Dispatcher(store, ()), analyzer), 1
            )
            analyzer.predict.assert_not_called()
            self.assertEqual(store.report()[0], {})

    def test_invalid_price(self):
        for prices in [["NaN", "0.5"], [1.1, -0.1], ["0.5"]]:
            with self.assertRaises(ValueError):
                gamma.parse_market(ROW | {"outcomePrices": prices})

    def test_no_fuzzy_team_match(self):
        for label in ["LA", "Los Angeles", "Boston Lakers"]:
            with self.assertRaises(ValueError):
                team_code(label)
