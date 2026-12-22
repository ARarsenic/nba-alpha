from dataclasses import dataclass
from datetime import datetime
from zoneinfo import ZoneInfo

EASTERN = ZoneInfo("America/New_York")


@dataclass(frozen=True)
class Game:
    game_id: str
    start: datetime
    away: str
    home: str

    @property
    def day(self):
        return self.start.astimezone(EASTERN).date().isoformat()

    @property
    def name(self):
        return f"{self.away} vs {self.home}"

    @property
    def slug(self):
        return f"nba-{self.away}-{self.home}-{self.day}".lower()
