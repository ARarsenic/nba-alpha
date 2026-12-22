"""Read-only deployment checks. Do not send provider credentials to other hosts."""

import logging
from decimal import Decimal

from .llm import OPENROUTER, LLMConfig

log = logging.getLogger(__name__)


def check_provider(http, config: LLMConfig) -> bool:
    if config.base_url != OPENROUTER:
        log.warning(
            "Custom endpoint: only local settings validated. Use check --probe to test inference."
        )
        return True

    def read(path, *, optional=False):
        response = http.get(
            f"{OPENROUTER}/{path}",
            headers={"Authorization": f"Bearer {config.key}"}
            if path != "models"
            else {},
            timeout=config.timeout,
            allow_redirects=False,
        )
        if optional and response.status_code in (401, 403):
            log.warning("Account credits unavailable to this key. Balance unverified.")
            return None
        response.raise_for_status()
        return response.json()["data"]

    key = read("key")
    model = next((item for item in read("models") if item["id"] == config.model), None)
    if model is None:
        log.error("Model not found in the OpenRouter catalog: %s", config.model)
        return False
    params = model.get("supported_parameters")
    if params and "response_format" not in params:
        log.warning("Model does not advertise JSON response_format support.")
    pricing = model["pricing"]
    paid = any(
        Decimal(str(pricing.get(k, "0"))) > 0
        for k in ("prompt", "completion", "request")
    )
    if paid:
        if (
            key.get("limit_remaining") is not None
            and Decimal(str(key["limit_remaining"])) <= 0
        ):
            log.error("OpenRouter key has reached its spending limit.")
            return False
        credits = read("credits", optional=True)
        if credits is not None and Decimal(str(credits["total_credits"])) <= Decimal(
            str(credits["total_usage"])
        ):
            log.error(
                "No remaining OpenRouter credits for this paid model. Check billing or choose an available model."
            )
            return False
    log.info(
        "OpenRouter authentication and model lookup succeeded. Inference not yet tested."
    )
    return True
