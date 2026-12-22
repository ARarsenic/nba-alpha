import logging
import sqlite3

from ..domain.signal import Signal
from ..storage.signals import SignalStore
from .base import Executor

log = logging.getLogger(__name__)


class Dispatcher:
    def __init__(self, store: SignalStore, executors: tuple[Executor, ...]):
        if len({e.name for e in executors}) != len(executors):
            raise ValueError("Executor names must be unique")
        self.store = store
        self.executors = executors

    def needs_analysis(self, game_id):
        if not self.executors:
            return True
        for executor in self.executors:
            try:
                if not executor.has_position(game_id):
                    return True
            except Exception:
                log.exception("%s position check failed", executor.name)
                return True
        return False

    def dispatch(self, signal: Signal) -> bool:
        self.store.save(signal)
        log.info(
            "%s | Signal %s | %s", signal.game.name, signal.signal_id, signal.decision
        )
        if signal.pick is None:
            return True
        ok = True
        for executor in self.executors:
            try:
                if executor.has_position(signal.game.game_id):
                    status = "DUPLICATE"
                else:
                    status = executor.execute(signal)
            except Exception:
                log.exception(
                    "%s failed for signal %s", executor.name, signal.signal_id
                )
                status = "ERROR"
                ok = False
            log.info("%s | %s | %s", signal.signal_id, executor.name, status)
            try:
                self.store.outcome(signal.signal_id, executor.name, status)
            except sqlite3.Error:
                log.exception(
                    "Cannot record %s outcome for %s", executor.name, signal.signal_id
                )
                ok = False
        return ok
