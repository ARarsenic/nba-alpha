"""Interface for accessing a signer by account without exporting key material."""

from contextlib import AbstractContextManager
from typing import Protocol

from .signer import Signer


class KeyStore(Protocol):
    def open_signer(self, address: str) -> AbstractContextManager[Signer]: ...
