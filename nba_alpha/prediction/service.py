"""Create independent forecasts or reuse the latest matching basketball snapshot."""

import json
import logging
from datetime import UTC, datetime, timedelta
from hashlib import sha256

from ..domain.prediction import Prediction, validate_blind
from .analyzer import basketball_input
from .prompts import BLIND_VERSION

log = logging.getLogger(__name__)


def encode(data):
    return json.dumps(
        data, sort_keys=True, allow_nan=False, ensure_ascii=False, separators=(",", ":")
    )


def profile(analyzer):
    config = analyzer.config
    return encode(
        {
            "model": config.model,
            "temperature": config.temperature,
            "max_tokens": config.max_tokens,
            "endpoint_hash": sha256(config.base_url.encode()).hexdigest(),
        }
    )


def reuse(store, game, condition, inputs, settings, ttl, now):
    row = store.latest(game.game_id)
    if not row or row["invalid"] or row["winner"]:
        return None
    created = datetime.fromisoformat(row["created"])
    expires = min(datetime.fromisoformat(row["expires_at"]), created + ttl, game.start)
    if (
        row["condition"] != condition
        or row["input_json"] != inputs
        or row["prompt_version"] != BLIND_VERSION
        or not created <= now < expires
        or (settings is not None and settings != row["profile"])
    ):
        store.invalidate(row["prediction_id"])
        return None
    result = json.loads(row["response_json"])
    validate_blind(result)
    return Prediction(row["prediction_id"], row["model"], result, expires)


def forecast(http, analyzer, store, game, condition, report, ttl_minutes):
    now = datetime.now(UTC)
    ttl = timedelta(minutes=ttl_minutes)
    inputs = encode(basketball_input(game, report))
    settings = profile(analyzer) if analyzer is not None else None
    cached = reuse(store, game, condition, inputs, settings, ttl, now)
    if cached:
        log.info(
            "%s | Reused prediction %s | Expires %s",
            game.name,
            cached.prediction_id,
            cached.expires_at.isoformat(),
        )
        return cached
    if analyzer is None:
        log.info("%s | No valid prediction. Refresh with run.", game.name)
        return None
    response = analyzer.predict(http, game, report)
    validate_blind(response)
    # Include inference time in the validity window. Reuse never extends it.
    expires = min(now + ttl, game.start.astimezone(UTC))
    if datetime.now(UTC) >= expires:
        raise ValueError("Prediction expired during inference")
    prediction = store.save(
        game,
        condition,
        analyzer.model,
        BLIND_VERSION,
        settings,
        inputs,
        response,
        now,
        expires,
    )
    log.info(
        "%s | Prediction %s | %s %.2f%% | %s %.2f%% | Confidence %s | Quality %s | Expires %s",
        game.name,
        prediction.prediction_id,
        game.home,
        response["home_probability"] * 100,
        game.away,
        response["away_probability"] * 100,
        response["confidence"],
        response["data_quality"],
        expires.isoformat(),
    )
    return prediction
