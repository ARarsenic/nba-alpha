import os
import unittest
from unittest.mock import Mock, patch

from nba_alpha import pipeline
from nba_alpha.prediction.llm import LLMConfig, complete_json
from nba_alpha.prediction.preflight import check_provider
from nba_alpha.providers.cbs import fetch_injuries
from nba_alpha.providers.cleaning_the_glass import fetch_preview_stats
from nba_alpha.providers.fantasydata import fetch_lineups
from tests.test_app import DAY, GAME, MODEL, ROW, fake_http


class ClientTests(unittest.TestCase):
    @patch.dict(
        os.environ,
        {
            "LLM_MODEL": "new",
            "LLM_API_KEY": "secret",
            "LLM_BASE_URL": "https://example.org/v1/",
            "LLM_TIMEOUT": "25",
            "LLM_TEMPERATURE": "0",
            "LLM_MAX_TOKENS": "512",
        },
        clear=True,
    )
    def test_parameters(self):
        config = LLMConfig.from_env()
        self.assertNotIn("secret", repr(config))
        http = Mock()
        http.post.return_value.json.return_value = {
            "choices": [{"message": {"content": "{}"}}]
        }
        self.assertEqual(complete_json(http, config, []), {})
        args, kwargs = http.post.call_args
        self.assertEqual(args[0], "https://example.org/v1/chat/completions")
        self.assertEqual(kwargs["timeout"], 25)
        self.assertEqual(kwargs["json"]["model"], "new")
        self.assertEqual(kwargs["json"]["temperature"], 0)
        self.assertEqual(kwargs["json"]["max_tokens"], 512)
        self.assertFalse(kwargs["allow_redirects"])

    @patch.dict(
        os.environ,
        {
            "LLM_MODEL": "x",
            "LLM_BASE_URL": "https://example.org",
        },
        clear=True,
    )
    def test_only_loopback_allows_an_empty_key(self):
        with self.assertRaises(ValueError):
            LLMConfig.from_env()
        os.environ["LLM_BASE_URL"] = "http://localhost:8000/v1"
        config = LLMConfig.from_env()
        self.assertFalse(config.key)
        http = Mock()
        with self.assertLogs(level="WARNING"):
            self.assertTrue(check_provider(http, config))
        http.get.assert_not_called()

    def test_invalid_settings(self):
        for options in [
            {"timeout": 0},
            {"timeout": float("inf")},
            {"temperature": float("nan")},
            {"max_tokens": -1},
            {"base_url": "http://example.org"},
            {"base_url": "https://user:pw@example.org"},
        ]:
            with self.assertRaises(ValueError):
                LLMConfig("test", "secret", **options)

    def test_bad_model_responses(self):
        http = Mock()
        for choice in [
            {"finish_reason": "length", "message": {"content": "{}"}},
            {"message": {"content": "[]"}},
            {"message": {"content": "invalid"}},
            {},
        ]:
            http.post.return_value.json.return_value = {"choices": [choice]}
            with self.assertRaises((TypeError, ValueError)):
                complete_json(http, LLMConfig("x", "test"), [])

    def test_model_errors(self):
        http = Mock()
        for status in (402, 429):
            http.post.return_value.status_code = status
            with self.assertRaisesRegex(ValueError, str(status)):
                complete_json(http, LLMConfig("x", "key"), [])

    def test_billing(self):
        for cost, credits, ok in [
            ("0.0001", 0, False),
            ("0.0001", 2, True),
            ("0", 0, True),
        ]:
            http = Mock()
            data = [
                {"limit_remaining": None},
                [{"id": "x", "pricing": {"prompt": cost}}],
                {"total_credits": credits, "total_usage": 0},
            ]
            http.get.return_value.json.side_effect = [{"data": d} for d in data]
            with self.assertLogs("nba_alpha.prediction.preflight", level="INFO"):
                self.assertEqual(check_provider(http, LLMConfig("x", "test")), ok)
            http.post.assert_not_called()


class IntelligenceTests(unittest.TestCase):
    @patch("nba_alpha.providers.cbs.requests.get")
    def test_injury_schema(self, get):
        get.return_value.text = """<div class="TableBaseWrapper"><span class="TeamName">Denver</span>
        <table class="TableBase-table"><thead><tr><th>Player</th><th>Status</th><th>Injury</th></tr></thead>
        <tbody><tr><td>Example</td><td>Out</td><td>Knee</td></tr></tbody></table></div>"""
        self.assertEqual(fetch_injuries()["DEN"][0]["status"], "Out")
        get.return_value.text = get.return_value.text.replace("Status", "New schema")
        self.assertEqual(fetch_injuries(), {})

    @patch("nba_alpha.providers.fantasydata.requests.get")
    def test_projected_lineups(self, get):
        players = "".join(
            f'<div class="text-nowrap"><a>P{i}</a></div>' for i in range(5)
        )
        get.return_value.text = f"""<div class="game"><div class="header">Lakers @ Nuggets 7:00 PM</div>
        <div class="lineup"><div class="away">{players}</div><div class="home">{players.replace("P1", "P0")}</div></div></div>"""
        self.assertEqual(
            fetch_lineups(GAME.day),
            {"LAL": ["P0", "P1", "P2", "P3", "P4"]},
        )

    @patch("nba_alpha.providers.cleaning_the_glass.requests.get")
    def test_restricted_preview(self, get):
        get.return_value.is_redirect = False
        get.return_value.text = """<div class="content_section"><h2>Overview + Four Factors</h2>
            <table class="stat_table"><tbody><tr><td>LAL offense</td><td>42</td></tr></tbody></table>
            </div>Subscribers&nbsp;only"""
        with self.assertLogs("nba_alpha.providers.cleaning_the_glass", level="WARNING"):
            stats = fetch_preview_stats(
                "https://www.cleaningtheglass.com/stats/game_preview", "fixture"
            )
        self.assertEqual(list(stats), ["four_factors"])
        self.assertEqual(
            get.call_args.args[0], "https://cleaningtheglass.com/stats/game_preview"
        )
        self.assertEqual(get.call_args.kwargs["cookies"], {"sessionid": "fixture"})
        self.assertFalse(get.call_args.kwargs["allow_redirects"])

    @patch("nba_alpha.providers.cleaning_the_glass.requests.get")
    def test_ctg_rejects_untrusted_preview_origin(self, get):
        with self.assertLogs("nba_alpha.providers.cleaning_the_glass", level="ERROR"):
            for url in (
                "http://cleaningtheglass.com/",
                "https://cleaningtheglass.com.example.org/",
            ):
                self.assertEqual(fetch_preview_stats(url, "fixture"), {})
        get.assert_not_called()

    @patch("nba_alpha.pipeline.espn.schedule", return_value=[GAME, GAME])
    @patch("nba_alpha.pipeline.Intelligence")
    def test_probe_at_most_once(self, reports, schedule):
        reports.return_value.for_game.return_value = {
            "injuries": {"LAL": [], "DEN": []},
            "lineups": {"LAL": list("ABCDE"), "DEN": list("FGHIJ")},
        }
        analyzer = Mock()
        analyzer.predict.return_value = MODEL
        for probe in (False, True):
            with self.assertLogs("nba_alpha.pipeline", level="INFO"):
                self.assertEqual(
                    pipeline.run(
                        fake_http(ROW), DAY, analyzer=analyzer, check=True, probe=probe
                    ),
                    0,
                )
            self.assertEqual(analyzer.predict.call_count, int(probe))
