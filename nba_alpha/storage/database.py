"""SQLite connections and file layout for isolated accounts."""

import sqlite3
from contextlib import closing, contextmanager
from pathlib import Path

from ..config import DB


@contextmanager
def connect(path: Path):
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path, timeout=10)) as db:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        yield db


def signal_path(path: Path):
    if str(path) == ":memory:":
        return path
    if path.resolve() == DB.resolve():
        return DB.with_name("signals.db")
    return path.with_name(path.name + ".signals.db")


def realistic_path(path: Path):
    if str(path) == ":memory:":
        return path
    if path.resolve() == DB.resolve():
        return DB.with_name("realistic.db")
    return path.with_name(path.name + ".realistic.db")


@contextmanager
def read_store(path: Path, store_type):
    """Read a consistent view of one SQLite file without initializing a missing store."""
    if not path.exists():
        yield None
        return
    uri = path.resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True, timeout=10)) as db:
        db.row_factory = sqlite3.Row
        db.execute("BEGIN")
        yield store_type(db)


def prediction_path(path: Path):
    if str(path) == ":memory:":
        return path
    if path.resolve() == DB.resolve():
        return DB.with_name("predictions.db")
    return path.with_name(path.name + ".predictions.db")
