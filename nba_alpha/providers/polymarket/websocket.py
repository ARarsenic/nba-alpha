"""Opt-in public market events. Execution always requests a fresh CLOB snapshot."""

from collections.abc import Sequence
from contextlib import asynccontextmanager


@asynccontextmanager
async def market_events(client, asset_ids: Sequence[str]):
    """Own the subscription lifetime. The caller owns the AsyncPublicClient."""
    from polymarket.streams import MarketSpec

    if isinstance(asset_ids, str) or not asset_ids:
        raise ValueError("Provide a nonempty sequence of asset IDs")
    spec = MarketSpec(
        asset_ids=tuple(dict.fromkeys(asset_ids)), custom_feature_enabled=True
    )
    async with await client.subscribe(spec) as events:
        yield events
