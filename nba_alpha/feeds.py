import json
from datetime import date, datetime
from decimal import Decimal

from .domain import Game, Market
from .teams import team_code

SCHEDULE = "https://site.api.espn.com/apis/site/v2/sports/basketball/nba/scoreboard"
GAMMA = "https://gamma-api.polymarket.com/markets"


def get_json(http, url, **params):
    response = http.get(url, params=params, timeout=12)
    response.raise_for_status()
    return response.json()


def schedule(http, day: date):
    data = get_json(http, SCHEDULE, dates=day.strftime("%Y%m%d"))
    for event in data["events"]:
        if event["status"]["type"]["name"] != "STATUS_SCHEDULED":
            continue
        teams = {
            c["homeAway"]: team_code(c["team"]["abbreviation"])
            for c in event["competitions"][0]["competitors"]
        }
        start = datetime.fromisoformat(event["date"])
        if start.tzinfo is None or teams["home"] == teams["away"]:
            raise ValueError("Invalid fixture")
        game = Game(event["id"], start, teams["away"], teams["home"])
        if game.day == day.isoformat():
            yield game


def parse_market(row):
    def pair(field):
        values = row[field]
        if isinstance(values, str):
            values = json.loads(values)
        if not isinstance(values, list) or len(values) != 2:
            raise ValueError(f"Expected two {field}")
        return values

    teams = [team_code(x) for x in pair("outcomes")]
    prices = [Decimal(str(p)) for p in pair("outcomePrices")]
    if (
        len(set(teams)) != 2
        or not row["conditionId"]
        or any(not p.is_finite() or not 0 <= p <= 1 for p in prices)
    ):
        raise ValueError("Invalid binary market")
    return Market(row["conditionId"], dict(zip(teams, prices)))


def quote(http, game: Game):
    rows = get_json(http, GAMMA, slug=game.slug)
    for row in rows:
        if not isinstance(row, dict):
            raise TypeError("Invalid Gamma response")
        if (
            row["slug"] != game.slug
            or row.get("sportsMarketType") != "moneyline"
            or row["closed"] is not False
            or row["active"] is not True
            or row.get("acceptingOrders") is not True
        ):
            continue
        market = parse_market(row)
        if set(market.prices) == {game.home, game.away} and all(
            0 < p < 1 for p in market.prices.values()
        ):
            return market
    return None


def winner(http, condition, side, opponent):
    for row in get_json(http, GAMMA, condition_ids=condition, closed="true"):
        if row["conditionId"] != condition or row["closed"] is not True:
            continue
        prices = parse_market(row).prices
        if set(prices) == {side, opponent} and set(prices.values()) == {0, 1}:
            return max(prices, key=prices.get)
    return None
