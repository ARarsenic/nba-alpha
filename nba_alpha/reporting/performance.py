import logging
from decimal import Decimal

from .reconciliation import price_difference, show_paired_costs, show_reconciliation

log = logging.getLogger(__name__)


def cost_report(ledger):
    gross = fees = fixed = impact = Decimal(0)
    for row in ledger.fills():
        impact += price_difference(row, ledger.scale)
        if row["pnl"] is not None:
            gross += Decimal(row["pnl"] + row["fee"] + row["fixed"]) / ledger.scale
            fees += Decimal(row["fee"]) / ledger.scale
            fixed += Decimal(row["fixed"]) / ledger.scale
    return {
        "impact": impact,
        "gross": gross,
        "fees": fees,
        "fixed": fixed,
        "net": gross - fees - fixed,
    }


def show_account(ledger, report=False):
    stats = ledger.summary()
    scale = ledger.scale
    log.info(
        "%s | Cash %.6f | Reserved %.6f | Realized P&L %+.6f | Pending %d/%d",
        ledger.name,
        stats["cash"] / scale,
        stats["reserved"] / scale,
        stats["pnl"] / scale,
        stats["pending"],
        stats["total"],
    )
    if "fees" in stats:
        log.info(
            "All fills | Taker fees %.5f | Fixed costs %.6f",
            stats["fees"] / scale,
            stats["fixed"] / scale,
        )
    if report:
        if ledger.name == "realistic":
            costs = cost_report(ledger)
            log.info(
                "All fills | Notional minus reference cost %+.6f (included in fills)",
                costs["impact"],
            )
            log.info(
                "Settled | Gross P&L %+.6f | Taker fees %.5f | Fixed costs %.6f | Net P&L %+.6f",
                costs["gross"],
                costs["fees"],
                costs["fixed"],
                costs["net"],
            )
        stats = ledger.performance()
        roi = f"{stats['pnl'] / stats['volume']:.2%}" if stats["volume"] else "n/a"
        log.info(
            "%s | Settled: %d | Wins: %d | Settled costs: %.6f | ROI: %s",
            ledger.name,
            stats["settled"],
            stats["wins"],
            stats["volume"] / scale,
            roi,
        )


def show_report(store):
    decisions, executions = store.report()
    log.info("Signals: %d | Decisions: %s", sum(decisions.values()), decisions)
    for item in executions:
        log.info("%s | %s: %d", item["executor"], item["outcome"], item["count"])


def report_accounts(accounts, store=None, *, detailed=False):
    if detailed and store is not None:
        show_report(store)
    result = 0
    for name, ledger in accounts.items():
        if ledger is not None:
            show_account(ledger, detailed)
        if detailed:
            result |= int(show_reconciliation(store, name, ledger))
    if detailed and accounts.get("paper") and accounts.get("realistic"):
        show_paired_costs(accounts["paper"], accounts["realistic"])
    if not any(accounts.values()):
        log.info("No enabled paper accounts found.")
    return result
