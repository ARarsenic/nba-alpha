"""Isolated order-book paper account. All persisted money uses integer millionths."""

import json
from contextlib import contextmanager
from dataclasses import asdict
from datetime import datetime
from decimal import Decimal
from pathlib import Path

from ..domain.game import EASTERN
from ..domain.market import Book
from ..domain.order import Estimate
from ..domain.signal import Signal
from ..risk.exposure import PER_CENT, SCALE, Exposure
from .database import connect


def units(money: Decimal) -> int:
    scaled = money * SCALE
    if scaled != int(scaled):
        raise ValueError("Unexpected precision in simulated fill")
    return int(scaled)


@contextmanager
def open_realistic(path: Path, initial_cents: int):
    with connect(path) as db:
        db.executescript("""
        CREATE TABLE IF NOT EXISTS book_account(
            id INTEGER PRIMARY KEY CHECK(id=1), opening INTEGER NOT NULL CHECK(opening>0)
        );
        CREATE TABLE IF NOT EXISTS attempts(
            signal_id TEXT PRIMARY KEY, game_id TEXT NOT NULL, day TEXT NOT NULL,
            condition TEXT NOT NULL, team TEXT NOT NULL, opponent TEXT NOT NULL,
            created TEXT DEFAULT CURRENT_TIMESTAMP, status TEXT NOT NULL,
            book TEXT NOT NULL, policy TEXT NOT NULL, estimate TEXT NOT NULL,
            shares INTEGER NOT NULL, cost INTEGER NOT NULL, fee INTEGER NOT NULL, fixed INTEGER NOT NULL,
            pnl INTEGER, settled TEXT, settlement_day TEXT
        );
        CREATE UNIQUE INDEX IF NOT EXISTS filled_game ON attempts(game_id) WHERE status='FILLED';
        CREATE UNIQUE INDEX IF NOT EXISTS filled_market ON attempts(condition) WHERE status='FILLED';
        """)
        with db:
            db.execute(
                "INSERT OR IGNORE INTO book_account VALUES(1,?)",
                (initial_cents * PER_CENT,),
            )
        yield BookAccount(db)


class BookAccount:
    name = "realistic"
    scale = SCALE

    def __init__(self, db):
        self.db = db

    def exists(self, game_id):
        return (
            self.db.execute(
                "SELECT 1 FROM attempts WHERE game_id=? AND status='FILLED'", (game_id,)
            ).fetchone()
            is not None
        )

    def summary(self):
        opening = self.db.execute("SELECT opening FROM book_account").fetchone()[0]
        row = self.db.execute("""SELECT COUNT(*) AS total, COUNT(*)-COUNT(pnl) AS pending,
            COALESCE(SUM(pnl),0) AS pnl, COALESCE(SUM(fee),0) AS fees,
            COALESCE(SUM(fixed),0) AS fixed, COALESCE(SUM(CASE WHEN pnl IS NULL THEN cost END),0) AS reserved
            FROM attempts WHERE status='FILLED'""").fetchone()
        return {
            **row,
            "initial": opening,
            "cash": opening + row["pnl"] - row["reserved"],
        }

    def performance(self):
        return self.db.execute("""SELECT COUNT(*) AS settled, COUNT(CASE WHEN pnl>0 THEN 1 END) AS wins,
            COALESCE(SUM(cost),0) AS volume,COALESCE(SUM(pnl),0) AS pnl
            FROM attempts WHERE pnl IS NOT NULL""").fetchone()

    def filled_ids(self):
        return {
            row[0]
            for row in self.db.execute(
                "SELECT signal_id FROM attempts WHERE status='FILLED'"
            )
        }

    def fills(self):
        return self.db.execute(
            "SELECT signal_id,estimate,shares,cost,fee,fixed,pnl FROM attempts WHERE status='FILLED'"
        )

    def exposure(self, day: str) -> Exposure:
        stats = self.summary()
        losses = self.db.execute(
            "SELECT COALESCE(SUM(-pnl),0) FROM attempts WHERE settlement_day=? AND pnl<0",
            (day,),
        ).fetchone()[0]

        return Exposure(stats["initial"], stats["cash"], stats["reserved"], losses)

    @contextmanager
    def reservation(self, signal: Signal):
        """Serialize duplicate detection, sizing and the resulting journal entry."""
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            duplicate = (
                self.exists(signal.game.game_id)
                or self.db.execute(
                    "SELECT 1 FROM attempts WHERE signal_id=? OR (condition=? AND status='FILLED')",
                    (signal.signal_id, signal.condition),
                ).fetchone()
            )
            yield not duplicate

    def record(self, signal: Signal, book: Book, result: Estimate, policy: dict):
        if not self.db.in_transaction:
            raise RuntimeError("Recording an order requires an active reservation")
        pick = signal.pick
        game = signal.game
        if not pick or result.cost > result.budget:
            raise ValueError("Invalid simulated order")
        opponent = game.home if pick.team == game.away else game.away
        audit = asdict(result) | {
            "vwap": result.vwap,
            "net_edge": result.net_edge,
            "raw_edge": pick.probability - pick.price,
            "execution_edge": pick.probability - result.vwap if result.vwap else None,
        }
        self.db.execute(
            """INSERT INTO attempts
            (signal_id,game_id,day,condition,team,opponent,status,book,policy,estimate,shares,cost,fee,fixed)
            VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                signal.signal_id,
                game.game_id,
                game.day,
                signal.condition,
                pick.team,
                opponent,
                result.status,
                json.dumps(asdict(book), default=str),
                json.dumps(policy, default=str),
                json.dumps(audit, default=str),
                units(result.shares),
                units(result.cost),
                units(result.fee),
                units(result.fixed),
            ),
        )

    def pending(self):
        return self.db.execute(
            "SELECT * FROM attempts WHERE status='FILLED' AND pnl IS NULL"
        ).fetchall()

    def settle(self, row, winner):
        if winner not in (row["team"], row["opponent"]):
            raise ValueError("Unknown winner")
        # All entry costs were already reserved. Never subtract the fee twice.
        pnl = (row["shares"] if winner == row["team"] else 0) - row["cost"]
        with self.db:
            updated = self.db.execute(
                """UPDATE attempts SET pnl=?,settled=CURRENT_TIMESTAMP,settlement_day=?
                WHERE signal_id=? AND status='FILLED' AND pnl IS NULL""",
                (pnl, datetime.now(EASTERN).date().isoformat(), row["signal_id"]),
            )
            return pnl if updated.rowcount else None
