from typing import Protocol

from ..domain.game import Game
from ..domain.market import Book
from ..domain.signal import Signal


class BookSource(Protocol):
    def snapshot(self, game: Game, condition: str, team: str) -> Book: ...


class Executor(Protocol):
    name: str

    def has_position(self, game_id: str) -> bool: ...
    def execute(self, signal: Signal) -> str: ...
