"""Configuration and transport for OpenAI-compatible chat endpoints."""

import json
import math
import os
from dataclasses import dataclass, field
from urllib.parse import urlsplit

OPENROUTER = "https://openrouter.ai/api/v1"


@dataclass(frozen=True)
class LLMConfig:
    model: str
    key: str = field(repr=False)
    base_url: str = OPENROUTER
    timeout: float = 60
    temperature: float = 0.2
    max_tokens: int | None = None

    def __post_init__(self):
        url = urlsplit(self.base_url)
        local = url.hostname in {"localhost", "127.0.0.1", "::1"}
        if (
            not url.hostname
            or url.username is not None
            or url.query
            or url.fragment
            or (url.scheme != "https" and not (local and url.scheme == "http"))
        ):
            raise ValueError(
                "LLM_BASE_URL must use HTTPS or local HTTP without credentials, query or fragment"
            )
        if not self.model or (not self.key and not local):
            raise ValueError("Set LLM_MODEL and LLM_API_KEY for the selected endpoint")
        if not math.isfinite(self.timeout) or self.timeout <= 0:
            raise ValueError("LLM_TIMEOUT must be positive and finite")
        if not 0 <= self.temperature <= 2:
            raise ValueError("LLM_TEMPERATURE must be between 0 and 2")
        if self.max_tokens is not None and self.max_tokens <= 0:
            raise ValueError("LLM_MAX_TOKENS must be positive")

    @classmethod
    def from_env(cls):
        base = (os.getenv("LLM_BASE_URL") or OPENROUTER).strip().rstrip("/")
        key = os.getenv("LLM_API_KEY", "").strip()
        if base == OPENROUTER and not key:
            key = os.getenv("OPENROUTER_API_KEY", "").strip()
            legacy = os.getenv("DASHSCOPE_API_KEY", "").strip()
            if not key and legacy.startswith("sk-or-"):
                key = legacy
        model = os.getenv("LLM_MODEL") or os.getenv("MODEL_NAME", "")
        limit = os.getenv("LLM_MAX_TOKENS", "").strip()
        try:
            timeout = float(os.getenv("LLM_TIMEOUT", "60"))
            temperature = float(os.getenv("LLM_TEMPERATURE", "0.2"))
            tokens = int(limit) if limit else None
        except ValueError:
            raise ValueError(
                "Check numeric LLM_TIMEOUT, LLM_TEMPERATURE and LLM_MAX_TOKENS"
            ) from None
        return cls(model.strip(), key, base, timeout, temperature, tokens)


def complete_json(http, config: LLMConfig, messages: list[dict]) -> dict:
    headers = {"Authorization": f"Bearer {config.key}"} if config.key else {}
    body = {
        "model": config.model,
        "temperature": config.temperature,
        "response_format": {"type": "json_object"},
        "messages": messages,
    }
    if config.max_tokens is not None:
        body["max_tokens"] = config.max_tokens
    response = http.post(
        f"{config.base_url}/chat/completions",
        headers=headers,
        json=body,
        timeout=config.timeout,
        allow_redirects=False,
    )
    if response.status_code == 429:
        raise ValueError("Model rate limited (HTTP 429). Check quota or retry later.")
    if response.status_code == 402:
        raise ValueError(
            "Model payment required (HTTP 402). Check available credits and token limit."
        )
    response.raise_for_status()
    try:
        choice = response.json()["choices"][0]
        if choice.get("finish_reason") in ("length", "error", "content_filter"):
            raise ValueError(
                "Incomplete LLM response. Check token limit and model availability"
            )
        result = json.loads(choice["message"]["content"])
    except (
        KeyError,
        IndexError,
        TypeError,
        AttributeError,
        json.JSONDecodeError,
    ) as exc:
        raise ValueError("Expected a chat completion containing valid JSON") from exc
    if not isinstance(result, dict):
        raise TypeError("Expected a JSON decision object")
    return result
