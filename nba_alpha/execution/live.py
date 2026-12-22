"""Live execution stays unavailable until an authenticated executor is implemented."""


def validate_live_mode(enabled: bool) -> None:
    if enabled:
        raise ValueError("Live execution is unavailable. Set LIVE_ENABLED=false.")
