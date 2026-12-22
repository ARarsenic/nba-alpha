from contextlib import contextmanager
from datetime import UTC, datetime
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

from ..domain.signal import Signal
from .database import connect


@contextmanager
def open_ledger(path: Path, initial_cash: int = 100000):
    with connect(path) as db:
        db.execute("""CREATE TABLE IF NOT EXISTS positions(
            game_id TEXT PRIMARY KEY, day TEXT NOT NULL, condition TEXT UNIQUE NOT NULL,
            team TEXT NOT NULL, opponent TEXT NOT NULL,
            price TEXT NOT NULL, probability TEXT NOT NULL,
            stake INTEGER NOT NULL CHECK(stake>0), model TEXT NOT NULL, reason TEXT NOT NULL,
            created TEXT DEFAULT CURRENT_TIMESTAMP,
            pnl INTEGER, settled TEXT, signal_id TEXT
        )""")
        with db:
            db.execute("BEGIN IMMEDIATE")
            columns = {
                row["name"] for row in db.execute("PRAGMA table_info(positions)")
            }
            if "signal_id" not in columns:
                db.execute("ALTER TABLE positions ADD COLUMN signal_id TEXT")
            db.execute(
                "CREATE UNIQUE INDEX IF NOT EXISTS position_signal ON positions(signal_id)"
            )
            db.execute("""CREATE TABLE IF NOT EXISTS account(
                id INTEGER PRIMARY KEY CHECK(id=1), initial_cash INTEGER NOT NULL CHECK(initial_cash>0))""")
            # Existing positions were funded under the original 1,000-unit balance.
            db.execute(
                """INSERT OR IGNORE INTO account VALUES
                (1,CASE WHEN EXISTS(SELECT 1 FROM positions) THEN 100000 ELSE ? END)""",
                (initial_cash,),
            )
        yield Ledger(db)


class Ledger:
    """Cash, stake and P&L are integer cents. NULL pnl means open."""

    scale = 100
    name = "paper"

    def __init__(self, db):
        self.db = db

    def summary(self):
        row = self.db.execute("""SELECT COUNT(*) AS total, COUNT(*)-COUNT(pnl) AS pending,
                 COALESCE(SUM(pnl),0) AS pnl,
                 COALESCE(SUM(CASE WHEN pnl IS NULL THEN stake ELSE 0 END),0) AS reserved
                 FROM positions""").fetchone()
        # A read-only report may precede the first migration of an existing ledger.
        has_account = self.db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='account'"
        ).fetchone()
        initial = (
            self.db.execute("SELECT initial_cash FROM account WHERE id=1").fetchone()[0]
            if has_account
            else 100000
        )
        return {
            **row,
            "initial": initial,
            "cash": initial + row["pnl"] - row["reserved"],
        }

    def performance(self):
        return self.db.execute("""SELECT COUNT(*) AS settled, COUNT(CASE WHEN pnl>0 THEN 1 END) AS wins,
            COALESCE(SUM(stake),0) AS volume, COALESCE(SUM(pnl),0) AS pnl
            FROM positions WHERE pnl IS NOT NULL""").fetchone()

    def exists(self, game_id):
        return (
            self.db.execute(
                "SELECT 1 FROM positions WHERE game_id=?", (game_id,)
            ).fetchone()
            is not None
        )

    def record(self, signal: Signal, size):
        """Size inside the write transaction to avoid spending the same cash twice."""
        game, pick = signal.game, signal.pick
        if not pick:
            raise ValueError("Only buy signals can open positions")
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            if self.exists(game.game_id):
                return None
            cash = self.summary()["cash"]
            if signal.expired(datetime.now(UTC)):
                raise TimeoutError("Signal expired while waiting for the ledger")
            stake = size(cash)
            if not 0 <= stake <= cash:
                raise ValueError("Stake exceeds available cash")
            if not stake:
                return 0
            opponent = game.away if pick.team == game.home else game.home
            result = self.db.execute(
                """INSERT INTO positions
                (signal_id,game_id,day,condition,team,opponent,price,probability,stake,model,reason)
                VALUES(?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT DO NOTHING""",
                (
                    signal.signal_id,
                    game.game_id,
                    game.day,
                    signal.condition,
                    pick.team,
                    opponent,
                    str(pick.price),
                    str(pick.probability),
                    stake,
                    signal.model,
                    pick.reason,
                ),
            )
            return stake if result.rowcount else None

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

    def filled_ids(self):
        if "signal_id" not in {
            r["name"] for r in self.db.execute("PRAGMA table_info(positions)")
        }:
            return set()
        return {
            row[0]
            for row in self.db.execute(
                "SELECT signal_id FROM positions WHERE signal_id IS NOT NULL"
            )
        }
