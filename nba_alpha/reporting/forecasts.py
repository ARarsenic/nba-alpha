"""Score the first forecast per game, including games without a fill."""

import json
import logging
from math import log as ln

from ..domain.prediction import probabilities

log = logging.getLogger(__name__)


def scores(rows):
    first = {}
    total = 0
    for row in rows:
        total += 1
        key = (row["game_id"], row["condition"])
        first.setdefault(key, row)
    scored = {}
    for key, row in first.items():
        if row["winner"] not in (row["home"], row["away"]):
            continue
        home, _ = probabilities(json.loads(row["response_json"]))
        probability = float(home)
        actual = int(row["home"] == row["winner"])
        correct = probability if actual else 1 - probability
        scored[key] = ((probability - actual) ** 2, -ln(max(1e-15, correct)))
    return total, len(first), scored


def print_scores(name, values):
    n = len(values)
    if n:
        log.info(
            "%s | Scored games %d | Brier %.6f | Log loss %.6f",
            name,
            n,
            sum(x[0] for x in values) / n,
            sum(x[1] for x in values) / n,
        )
    else:
        log.info("%s | No scored games yet", name)


def show_forecasts(store):
    total, games, values = scores(store.history())
    log.info("Predictions %d | Unique games %d", total, games)
    print_scores("First forecast", values.values())
