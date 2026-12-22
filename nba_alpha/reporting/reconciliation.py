"""Cross-check recorded executions without modifying either ledger."""

import json
import logging
from dataclasses import dataclass
from decimal import Decimal

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Discrepancies:
    missing_outcomes: set[str]
    missing_positions: set[str]


def reconcile(store, name, ledger) -> Discrepancies:
    recorded = store.filled_ids(name) if store is not None else set()
    actual = ledger.filled_ids() if ledger is not None else set()
    return Discrepancies(actual - recorded, recorded - actual)


def show_reconciliation(store, name, ledger):
    issues = reconcile(store, name, ledger)
    for label, ids in (
        ("missing FILLED outcome", issues.missing_outcomes),
        ("missing position", issues.missing_positions),
    ):
        for signal_id in sorted(ids):
            log.warning("%s | %s | %s", name, signal_id, label)
    return bool(issues.missing_positions or issues.missing_outcomes)


def price_difference(row, scale):
    reference = Decimal(json.loads(row["estimate"])["reference"])
    notional = row["cost"] - row["fee"] - row["fixed"]
    return (notional - reference * row["shares"]) / scale


def paired_costs(ideal, realistic):
    """Compare the same quantity on both sides of each matched signal."""
    ids = ideal.filled_ids()
    paired = 0
    price_delta = fees = fixed = Decimal(0)
    for row in realistic.fills():
        if row["signal_id"] in ids:
            paired += 1
            price_delta += price_difference(row, realistic.scale)
            fees += Decimal(row["fee"]) / realistic.scale
            fixed += Decimal(row["fixed"]) / realistic.scale
    return paired, price_delta, fees, fixed


def show_paired_costs(ideal, realistic):
    count, delta, fees, fixed = paired_costs(ideal, realistic)
    log.info(
        "Matched signals: %d | Same shares vs reference | Price difference %+.6f | Fees %.5f | Fixed %.6f | Extra cost %+.6f",
        count,
        delta,
        fees,
        fixed,
        delta + fees + fixed,
    )
