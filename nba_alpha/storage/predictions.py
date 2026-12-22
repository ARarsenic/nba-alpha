"""Append-only model responses. Settlement and cache invalidation are separate."""

import json
from contextlib import contextmanager
from datetime import UTC
from uuid import uuid4

from ..domain.prediction import Prediction
from .database import connect


@contextmanager
def open_predictions(path):
    with connect(path) as db:
        db.executescript("""
        CREATE TABLE IF NOT EXISTS predictions(
            prediction_id TEXT PRIMARY KEY, game_id TEXT NOT NULL,
            start TEXT NOT NULL, home TEXT NOT NULL, away TEXT NOT NULL,
            condition TEXT NOT NULL,
            model TEXT NOT NULL, prompt_version TEXT NOT NULL, profile TEXT NOT NULL,
            input_json TEXT NOT NULL, response_json TEXT NOT NULL,
            created TEXT NOT NULL, expires_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS by_game ON predictions(game_id);
        CREATE TABLE IF NOT EXISTS invalidated(
            prediction_id TEXT PRIMARY KEY REFERENCES predictions(prediction_id),
            created TEXT DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS results(
            condition TEXT PRIMARY KEY, winner TEXT NOT NULL, created TEXT DEFAULT CURRENT_TIMESTAMP
        );
        """)
        yield PredictionStore(db)


class PredictionStore:
    def __init__(self, db):
        self.db = db

    def latest(self, game_id):
        return self.db.execute(
            """
            SELECT p.*,i.prediction_id AS invalid,r.winner FROM predictions p
            LEFT JOIN invalidated i USING(prediction_id)
            LEFT JOIN results r USING(condition)
            WHERE game_id=? ORDER BY p.rowid DESC LIMIT 1
        """,
            (game_id,),
        ).fetchone()

    def invalidate(self, prediction_id):
        with self.db:
            self.db.execute(
                "INSERT OR IGNORE INTO invalidated(prediction_id) VALUES(?)",
                (prediction_id,),
            )

    def save(
        self,
        game,
        condition,
        model,
        version,
        profile,
        inputs,
        response,
        created,
        expiry,
    ):
        prediction = Prediction(uuid4().hex, model, response, expiry)
        with self.db:
            self.db.execute(
                """INSERT INTO predictions
                (prediction_id,game_id,start,home,away,condition,model,prompt_version,
                 profile,input_json,response_json,created,expires_at)
                VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    prediction.prediction_id,
                    game.game_id,
                    game.start.astimezone(UTC).isoformat(),
                    game.home,
                    game.away,
                    condition,
                    model,
                    version,
                    profile,
                    inputs,
                    json.dumps(response, allow_nan=False, ensure_ascii=False),
                    created.isoformat(),
                    expiry.isoformat(),
                ),
            )
        return prediction

    def pending(self, now):
        return self.db.execute(
            """
            SELECT DISTINCT condition,home,away FROM predictions
            WHERE start<=? AND condition NOT IN (SELECT condition FROM results)
        """,
            (now.astimezone(UTC).isoformat(),),
        ).fetchall()

    def resolve(self, condition, winner):
        with self.db:
            self.db.execute(
                "INSERT OR IGNORE INTO results(condition,winner) VALUES(?,?)",
                (condition, winner),
            )

    def history(self):
        return self.db.execute("""SELECT p.game_id,p.condition,p.response_json,p.model,r.winner,p.home,p.away
            FROM predictions p LEFT JOIN results r USING(condition)
            ORDER BY p.rowid""")
