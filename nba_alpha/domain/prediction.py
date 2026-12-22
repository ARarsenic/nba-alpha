from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal


@dataclass(frozen=True)
class Pick:
    team: str
    probability: Decimal
    price: Decimal
    reason: str


@dataclass(frozen=True)
class Prediction:
    prediction_id: str
    model: str
    response: dict
    expires_at: datetime


def probabilities(response: dict) -> tuple[Decimal, Decimal]:
    values = [response["home_probability"], response["away_probability"]]
    if any(type(v) not in (int, float) or not 0 <= v <= 1 for v in values):
        raise ValueError("Invalid probability")
    home, away = (Decimal(str(v)) for v in values)
    if abs(home + away - 1) > Decimal("0.0001"):
        raise ValueError("Probabilities must sum to one")
    return home, away


def validate_blind(response: dict):
    if set(response) != {
        "home_probability",
        "away_probability",
        "data_quality",
        "confidence",
        "uncertainty_factors",
        "key_factors",
        "reasoning",
    }:
        raise ValueError("Unexpected forecast fields")
    values = probabilities(response)
    for name in ("confidence", "data_quality"):
        if response[name] not in ("HIGH", "MEDIUM", "LOW"):
            raise ValueError(f"Invalid {name}")
    for name in ("uncertainty_factors", "key_factors"):
        if not isinstance(response[name], list) or any(
            not isinstance(item, str) or not item.strip() for item in response[name]
        ):
            raise ValueError(f"Invalid {name}")
    if not isinstance(response["reasoning"], str) or not response["reasoning"].strip():
        raise ValueError("Missing evidence summary")
    return values
