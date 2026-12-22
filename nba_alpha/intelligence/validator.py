import logging

from ..providers.cleaning_the_glass import PREVIEW_SECTIONS

logger = logging.getLogger(__name__)


def validate_report(game, report, *, ctg_enabled=False):
    """Require either injury coverage or complete lineups for both teams."""
    teams = (game.away, game.home)
    injuries = report["injuries"]
    lineups = report.get("lineups", {})
    missing_injuries = [t for t in teams if injuries.get(t) is None]
    missing_lineups = [t for t in teams if len(lineups.get(t) or []) != 5]
    if missing_injuries or missing_lineups:
        logger.warning(
            "%s | Missing injuries: %s | Missing projected starters: %s",
            game.name,
            missing_injuries,
            missing_lineups,
        )
    if missing_injuries and missing_lineups:
        raise ValueError("Insufficient injury and lineup coverage")
    if ctg_enabled:
        missing = [key for key in ("records", *PREVIEW_SECTIONS) if not report.get(key)]
        if missing:
            logger.warning(
                "%s | Missing optional CTG data: %s", game.name, ", ".join(missing)
            )
    logger.info(
        "%s | Injuries: %s | Projected starters: %s | CTG sections: %d/%d",
        game.name,
        [len(injuries[t]) if t not in missing_injuries else None for t in teams],
        [len(lineups.get(t) or []) for t in teams],
        sum(bool(report.get(key)) for key in PREVIEW_SECTIONS),
        len(PREVIEW_SECTIONS),
    )
