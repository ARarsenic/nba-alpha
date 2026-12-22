import logging
import time
from datetime import datetime, timedelta

from .domain.game import EASTERN
from .pipeline import COMMAND_ERRORS

log = logging.getLogger(__name__)


def next_job(now, interval=0):
    # Compute local wall times daily so DST changes do not shift future jobs.
    for hour, command in [(2, "settle"), (14, "run")]:
        when = now.replace(hour=hour, minute=0, second=0, microsecond=0)
        if when.timestamp() > now.timestamp():
            return when, command
    if interval:
        start = now.replace(hour=14, minute=0, second=0, microsecond=0)
        step = timedelta(minutes=interval)
        when = start + ((now - start) // step + 1) * step
        if when.date() == now.date():
            return when, "reprice"
    return (now + timedelta(days=1)).replace(
        hour=2, minute=0, second=0, microsecond=0
    ), "settle"


def schedule(execute_job, forecast):
    while True:
        when, command = next_job(datetime.now(EASTERN), forecast.reprice_minutes)
        if command == "reprice" and forecast.auto_refresh:
            command = "run"
        log.info(
            "Next job: %s at %s",
            command,
            datetime.fromtimestamp(when.timestamp(), EASTERN),
        )
        while (remaining := when.timestamp() - time.time()) > 0:
            time.sleep(min(60, remaining))
        try:
            if execute_job(command):
                log.warning("%s completed with errors", command)
        except COMMAND_ERRORS as exc:
            log.error("%s failed: %s", command, exc)
