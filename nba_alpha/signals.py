"""Durable model decisions and per-executor outcomes."""

import sqlite3
from contextlib import closing, contextmanager
from pathlib import Path

from .domain import Signal


@contextmanager
def open_signals(path: Path):
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path, timeout=10)) as db:
        db.row_factory = sqlite3.Row
        db.executescript("""
        PRAGMA foreign_keys=ON;
        CREATE TABLE IF NOT EXISTS signals(
            signal_id TEXT PRIMARY KEY, created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            game_id TEXT NOT NULL, start TEXT NOT NULL, away TEXT NOT NULL, home TEXT NOT NULL,
            condition TEXT NOT NULL, away_price TEXT NOT NULL, home_price TEXT NOT NULL,
            model TEXT NOT NULL, response_json TEXT NOT NULL, decision TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS executions(
            signal_id TEXT REFERENCES signals(signal_id), executor TEXT NOT NULL,
            outcome TEXT NOT NULL, created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY(signal_id, executor)
        );
        """)
        yield SignalStore(db)


class SignalStore:
    def __init__(self, db):
        self.db = db

    def save(self, signal: Signal):
        g = signal.game
        with self.db:
            self.db.execute(
                """INSERT INTO signals
                (signal_id,game_id,start,away,home,condition,away_price,home_price,model,response_json,decision)
                VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    signal.signal_id,
                    g.game_id,
                    g.start.isoformat(),
                    g.away,
                    g.home,
                    signal.condition,
                    str(signal.away_price),
                    str(signal.home_price),
                    signal.model,
                    signal.response_json,
                    signal.decision,
                ),
            )

    def outcome(self, signal_id, name, status):
        with self.db:
            self.db.execute(
                "INSERT INTO executions(signal_id,executor,outcome) VALUES(?,?,?)",
                (signal_id, name, status),
            )

    def report(self):
        decisions = dict(
            self.db.execute("SELECT decision,COUNT(*) FROM signals GROUP BY decision")
        )
        executions = self.db.execute("""SELECT executor,outcome,COUNT(*) AS count FROM executions
            GROUP BY executor,outcome ORDER BY executor,outcome""").fetchall()
        return decisions, executions
