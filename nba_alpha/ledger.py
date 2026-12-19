import sqlite3
from contextlib import closing, contextmanager
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

from .domain import Game, Market, Pick


@contextmanager
def open_ledger(path: Path):
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path, timeout=10)) as db:
        db.row_factory = sqlite3.Row
        db.execute("""CREATE TABLE IF NOT EXISTS positions(
            game_id TEXT PRIMARY KEY, day TEXT NOT NULL, condition TEXT UNIQUE NOT NULL,
            team TEXT NOT NULL, opponent TEXT NOT NULL,
            price TEXT NOT NULL, probability TEXT NOT NULL,
            stake INTEGER NOT NULL CHECK(stake>0), model TEXT NOT NULL, reason TEXT NOT NULL,
            created TEXT DEFAULT CURRENT_TIMESTAMP,
            pnl INTEGER, settled TEXT
        )""")
        yield Ledger(db)


class Ledger:
    """Cash, stake and P&L are integer cents. NULL pnl means open."""

    def __init__(self, db):
        self.db = db

    def summary(self):
        row = self.db.execute("""SELECT COUNT(*) AS total, COUNT(*)-COUNT(pnl) AS pending,
                 COALESCE(SUM(pnl),0) AS pnl,
                 COALESCE(SUM(CASE WHEN pnl IS NULL THEN stake ELSE 0 END),0) AS reserved
                 FROM positions""").fetchone()
        return {**row, "cash": 100000 + row["pnl"] - row["reserved"]}

    def exists(self, game_id):
        return (
            self.db.execute(
                "SELECT 1 FROM positions WHERE game_id=?", (game_id,)
            ).fetchone()
            is not None
        )

    def record(self, game: Game, market: Market, pick: Pick, model: str):
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            stake = min(5000, self.summary()["cash"] // 10)
            if stake < 200:
                return 0
            opponent = game.away if pick.team == game.home else game.home
            result = self.db.execute(
                """INSERT INTO positions
                (game_id,day,condition,team,opponent,price,probability,stake,model,reason)
                VALUES(?,?,?,?,?,?,?,?,?,?) ON CONFLICT DO NOTHING""",
                (
                    game.game_id,
                    game.day,
                    market.condition,
                    pick.team,
                    opponent,
                    str(pick.price),
                    str(pick.probability),
                    stake,
                    model,
                    pick.reason,
                ),
            )
            return stake if result.rowcount else 0

    def pending(self):
        return self.db.execute("SELECT * FROM positions WHERE pnl IS NULL").fetchall()

    def settle(self, row, winner):
        if winner not in (row["team"], row["opponent"]):
            raise ValueError("Unknown winner")
        stake = row["stake"]
        pnl = -stake
        if winner == row["team"]:
            pnl += int(
                (stake / Decimal(row["price"])).to_integral_value(
                    rounding=ROUND_HALF_UP
                )
            )
        with self.db:
            result = self.db.execute(
                """UPDATE positions SET pnl=?, settled=CURRENT_TIMESTAMP
                WHERE game_id=? AND pnl IS NULL""",
                (pnl, row["game_id"]),
            )
            return pnl if result.rowcount else None
