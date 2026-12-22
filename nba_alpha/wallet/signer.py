"""Contract for a future external signer. No private keys enter the trading pipeline."""

from collections.abc import Mapping
from typing import Any, Protocol


class Signer(Protocol):
    @property
    def address(self) -> str: ...
    def sign_typed_data(self, message: Mapping[str, Any]) -> bytes: ...
