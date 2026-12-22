import json
import os
import unittest
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal as D
from pathlib import Path
from types import SimpleNamespace as Obj
from unittest.mock import Mock, patch

from nba_alpha.config import ExecutionConfig
from nba_alpha.domain.game import EASTERN
from nba_alpha.domain.market import Book, Level
from nba_alpha.execution.realistic_paper import RealisticExecutor
from nba_alpha.providers.polymarket.clob import PolymarketBooks, taker_rate
from nba_alpha.reporting.performance import cost_report
from nba_alpha.risk.limits import Limits
from nba_alpha.risk.manager import PaperRisk
from nba_alpha.storage.orders import open_realistic
from nba_alpha.strategy.costs import taker_fee
from nba_alpha.strategy.engine import evaluate_signal
from nba_alpha.strategy.liquidity import estimate
from tests.test_app import GAME, MARKET, MODEL


def snapshot(**changes):
    book = Book(
        MARKET.condition,
        "asset",
        "LAL",
        datetime.now(UTC),
        D(".01"),
        D(5),
        D(".05"),
        (Level(D(".39"), D(10000)),),
        (Level(D(".40"), D(10000)),),
    )
    return replace(book, **changes)


def simulate(book=None, prob=".60", budget="50", **limits):
    return estimate(
        book or snapshot(),
        D(".40"),
        D(prob),
        D(budget),
        D(2),
        Limits(**limits),
        datetime.now(UTC),
    )


class CostTests(unittest.TestCase):
    def test_official_fee_curve_and_rounding(self):
        for price, expected in [
            (".5", "1.25"),
            (".4", "1.2"),
            (".1", ".45"),
            (".9", ".45"),
        ]:
            self.assertEqual(taker_fee(D(100), D(price), D(".05")), D(expected))
        self.assertEqual(taker_fee(D(".01"), D(".001"), D(".05")), 0)
        self.assertEqual(taker_fee(D("56.11"), D(".43"), D(".05")), D(".68763"))

    def test_free_and_unknown_fees(self):
        self.assertEqual(taker_rate(Obj(fees_enabled=False)), 0)
        for schedule in [
            None,
            Obj(exponent=2),
            Obj(exponent=1, taker_only=True, rate=None),
        ]:
            with self.assertRaises(ValueError):
                taker_rate(Obj(fees_enabled=True, fee_schedule=schedule))
        self.assertEqual(simulate(snapshot(rate=D(0))).shares, 125)

    def test_multiple_prices(self):
        book = snapshot(
            asks=(
                Level(D(".40"), D("10.004")),
                Level(D(".41"), D(100)),
                Level(D(".42"), D(400)),
            )
        )
        result = simulate(book, participation=D(1))
        self.assertEqual(result.shares, 110)
        self.assertEqual(result.fee, D(".12") + D("1.20950"))
        self.assertEqual(result.cost, D("46.3295"))
        self.assertEqual(result.vwap, D(45) / 110)
        self.assertEqual(result.net_edge, D(".6") - result.cost / 110)

    def test_all_in_budget_includes_fixed_cost(self):
        result = simulate(fixed_cost=D(".50"))
        self.assertLessEqual(result.cost, 50)
        self.assertEqual(result.shares, D("120.14"))
        self.assertEqual(result.cost, D("49.99768"))
        self.assertEqual(simulate(prob=".462", fixed_cost=D(".01")).status, "NET_EDGE")

    def test_reference_edge_lost_to_fee(self):
        self.assertEqual(simulate(prob=".46").status, "NET_EDGE")
        self.assertEqual(simulate(prob=".462").status, "FILLED")
        self.assertEqual(simulate(snapshot(rate=D(0)), prob=".45").status, "FILLED")

    def test_executable_depth_only(self):
        book = snapshot(asks=(Level(D(".40"), D(100)), Level(D(".41"), D(100000))))
        result = simulate(book, prob=".47")
        self.assertEqual(result.entry_depth, D(40))
        self.assertEqual(result.status, "FILLED")
        self.assertEqual(result.cost - result.fee, D(2))
        self.assertEqual(result.cost, D("2.06"))
        self.assertEqual(
            simulate(snapshot(bids=(Level(D(".39"), D(99)),))).status,
            "INSUFFICIENT_DEPTH",
        )

    def test_books_rejected(self):
        now = datetime.now(UTC)
        for change, reason in [
            ({"timestamp": now - timedelta(seconds=60)}, "STALE_BOOK"),
            ({"timestamp": now + timedelta(seconds=20)}, "STALE_BOOK"),
            ({"asks": ()}, "EMPTY_BOOK"),
            ({"bids": (Level(D(".37"), D(100)),)}, "BAD_SPREAD"),
            ({"bids": (Level(D(".41"), D(100)),)}, "BAD_SPREAD"),
            (
                {
                    "bids": (Level(D(".41"), D(100)),),
                    "asks": (Level(D(".42"), D(100)),),
                },
                "PRICE_MOVED",
            ),
            ({"minimum": D(500)}, "INSUFFICIENT_DEPTH"),
        ]:
            result = simulate(snapshot(**change))
            self.assertEqual(result.status, reason)
            self.assertEqual(result.cost, 0)
        with self.assertRaises(ValueError):
            snapshot(asks=(Level(D(".405"), D(100)),))

    def test_grid_never_overspends(self):
        for price in (D(".02"), D(".25"), D(".5"), D(".77"), D(".93")):
            book = snapshot(
                asks=(Level(price, D(50000)),),
                bids=(Level(price - D(".01"), D(50000)),),
            )
            for amount in range(200, 10001, 113):
                budget = D(amount) / 100
                result = estimate(
                    book, price, D(1), budget, D(2), Limits(), datetime.now(UTC)
                )
                self.assertLessEqual(result.cost, budget)
                if result.shares:
                    self.assertGreaterEqual(result.net_edge, D(".05"))
                    self.assertEqual(result.cost, price * result.shares + result.fee)


class AdapterTests(unittest.TestCase):
    def test_match_by_team_not_index(self):
        client = Mock()
        client.get_market.return_value = Obj(
            slug=GAME.slug,
            condition_id="abc",
            sports=Obj(sports_market_type="moneyline", game_start_time=GAME.start),
            state=Obj(
                active=True,
                closed=False,
                archived=False,
                enable_order_book=True,
                accepting_orders=True,
            ),
            trading=Obj(
                seconds_delay=0,
                taker_delay_ms=None,
                fees_enabled=True,
                fee_schedule=Obj(rate=D(".04"), exponent=1, taker_only=True),
                minimum_order_size=D(5),
                minimum_tick_size=D(".01"),
            ),
            outcomes=Obj(
                yes=Obj(label="Nuggets", position_id="home"),
                no=Obj(label="Lakers", position_id="away"),
            ),
        )
        client.get_order_book.return_value = Obj(
            condition_id="abc",
            asset_id="away",
            timestamp=datetime.now(UTC),
            min_order_size=D(5),
            tick_size=D(".01"),
            bids=[],
            asks=[Level(D(".41"), D(4)), Level(D(".4"), D(9))],
        )
        gateway = PolymarketBooks(client)
        book = gateway.snapshot(GAME, "abc", "LAL")
        client.get_order_book.assert_called_once_with(asset_id="away")
        self.assertEqual(book.asks[0].price, D(".4"))
        self.assertEqual(book.rate, D(".04"))
        client.get_order_book.return_value.asset_id = "other"
        with self.assertRaises(ValueError):
            gateway.snapshot(GAME, "abc", "LAL")


class AccountTests(unittest.TestCase):
    def setUp(self):
        self.account = self.enterContext(open_realistic(Path(":memory:"), 100000))
        self.signal = evaluate_signal(
            GAME,
            MARKET,
            "fixture",
            MODEL | {"away_probability": 0.6, "home_probability": 0.4},
        )
        self.source = Mock()
        self.source.snapshot.return_value = snapshot()
        self.executor = RealisticExecutor(
            self.account, self.source, PaperRisk(), Limits()
        )

    def test_reject_stores_snapshot_without_reservation(self):
        self.assertEqual(
            self.executor.execute(evaluate_signal(GAME, MARKET, "fixture", MODEL)),
            "NET_EDGE",
        )
        row = self.account.db.execute("SELECT * FROM attempts").fetchone()
        self.assertEqual(json.loads(row["book"])["rate"], "0.05")
        self.assertEqual(self.account.summary()["cash"], 1000000000)
        self.assertEqual(self.account.pending(), [])

    def test_win_no_double_charge(self):
        self.assertEqual(self.executor.execute(self.signal), "FILLED")
        self.assertEqual(self.executor.execute(self.signal), "DUPLICATE")
        row = self.account.pending()[0]
        self.assertEqual(row["fee"], 1456200)
        self.assertEqual(self.account.summary()["reserved"], row["cost"])
        self.assertEqual(self.account.settle(row, "LAL"), row["shares"] - row["cost"])
        self.assertIsNone(self.account.settle(row, "DEN"))
        self.assertEqual(
            self.account.summary()["cash"], 1000000000 + row["shares"] - row["cost"]
        )
        self.assertEqual(self.account.performance()["volume"], row["cost"])
        costs = cost_report(self.account)
        self.assertEqual(costs["net"], D(row["shares"] - row["cost"]) / 1000000)
        self.assertEqual(costs["fees"], D("1.4562"))
        self.assertEqual(costs["impact"], 0)

    def test_loss_and_reserved_exposure(self):
        self.executor.limits = Limits(daily_loss_ratio=D(".02"))
        self.executor.execute(self.signal)
        row = self.account.pending()[0]
        self.assertLessEqual(row["cost"], 20000000)
        day = datetime.now(EASTERN).date().isoformat()
        self.assertLess(
            self.executor.risk.budget(self.account.exposure(day), self.executor.limits),
            D(".01"),
        )
        self.assertEqual(self.account.settle(row, "DEN"), -row["cost"])
        self.assertLess(
            self.executor.risk.budget(self.account.exposure(day), self.executor.limits),
            D(".01"),
        )
        self.assertEqual(
            self.executor.risk.budget(
                self.account.exposure("2100-01-01"), self.executor.limits
            ),
            D(20),
        )

    @patch.dict(os.environ, {"PAPER_ENABLED": "false"}, clear=True)
    def test_switches(self):
        self.assertFalse(ExecutionConfig.from_env().realistic)
        os.environ["REALISTIC_ENABLED"] = "true"
        self.assertTrue(ExecutionConfig.from_env().realistic)
        os.environ["BOOK_PARTICIPATION"] = "1.1"
        with self.assertRaises(ValueError):
            ExecutionConfig.from_env()
