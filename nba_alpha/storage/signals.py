"""Durable model decisions and per-executor outcomes."""

from contextlib import contextmanager
from pathlib import Path

from ..domain.signal import Signal
from .database import connect


@contextmanager
def open_signals(path: Path):
    with connect(path) as db:
        db.executescript("""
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
        with db:
            db.execute("BEGIN IMMEDIATE")
            columns = {row["name"] for row in db.execute("PRAGMA table_info(signals)")}
            if "prediction_id" not in columns:
                db.execute("ALTER TABLE signals ADD COLUMN prediction_id TEXT")
            if "selected_team" not in columns:
                db.execute("ALTER TABLE signals ADD COLUMN selected_team TEXT")
            db.execute(
                "CREATE INDEX IF NOT EXISTS prediction_signals ON signals(prediction_id)"
            )
        yield SignalStore(db)


class SignalStore:
    def __init__(self, db):
        self.db = db

    def save(self, signal: Signal):
        g = signal.game
        with self.db:
            self.db.execute(
                """INSERT INTO signals
                (signal_id,game_id,start,away,home,condition,away_price,home_price,model,response_json,decision,prediction_id,selected_team)
                VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""",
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
                    signal.prediction_id,
                    signal.pick.team if signal.pick else None,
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

    def filled_ids(self, executor):
        return {
            row[0]
            for row in self.db.execute(
                "SELECT signal_id FROM executions WHERE executor=? AND outcome='FILLED'",
                (executor,),
            )
        }
