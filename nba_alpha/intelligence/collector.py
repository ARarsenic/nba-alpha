from ..providers import cbs, fantasydata
from ..providers import cleaning_the_glass as ctg
from .snapshot import Snapshot


class Intelligence:
    """Collect one snapshot per run, fetching optional details only for matched games."""

    def __init__(self, day, cookie):
        self.cookie = cookie
        self.snapshot = Snapshot(
            day,
            cbs.fetch_injuries(),
            fantasydata.fetch_lineups(day),
            ctg.fetch_previews(day, cookie) if cookie else [],
        )

    def for_game(self, game):
        report, url = self.snapshot.for_game(game)
        if url:
            report.update(ctg.fetch_preview_stats(url, self.cookie))
        return report
