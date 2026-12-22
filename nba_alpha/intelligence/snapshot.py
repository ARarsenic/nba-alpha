from dataclasses import dataclass

from ..domain.game import Game


@dataclass(frozen=True)
class Snapshot:
    """Daily provider data. A game receives only its own team records."""

    day: str
    injuries: dict
    lineups: dict
    previews: list

    def for_game(self, game: Game):
        if game.day != self.day:
            raise ValueError("Fixture and report dates differ")
        teams = (game.away, game.home)
        report = {
            "injuries": {t: self.injuries.get(t) for t in teams},
            "lineups": {t: self.lineups.get(t) for t in teams},
        }
        for card in self.previews:
            if {t["team"] for t in card["teams"]} == set(teams):
                report["records"] = card["teams"]
                return report, card["preview_url"]
        return report, None
