from datetime import date, datetime

from ..domain.game import Game
from .http import get_json
from .teams import team_code

SCHEDULE = "https://site.api.espn.com/apis/site/v2/sports/basketball/nba/scoreboard"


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
