"""
Thin wrapper around py-clob-client for Polymarket.

Auth: CLOB API key (L2) + Polygon private key (L1).
Polymarket CLOB docs: https://docs.polymarket.com/
py-clob-client: https://github.com/Polymarket/py-clob-client
"""

import logging
from typing import Any

from py_clob_client.client import ClobClient
from py_clob_client.clob_types import ApiCreds, OrderArgs
from py_clob_client.order_builder.constants import BUY, SELL
from py_clob_client.constants import POLYGON

from config.settings import settings

logger = logging.getLogger(__name__)

POLYMARKET_HOST = "https://clob.polymarket.com"


class PolyClobClient:
    def __init__(self) -> None:
        self._client: ClobClient | None = None

    def connect(self) -> None:
        if not settings.polygon_wallet_private_key:
            if settings.dry_run:
                logger.warning(
                    "No POLYGON_WALLET_PRIVATE_KEY set — running in read-only dry-run mode. "
                    "Market data and signals will work. Order placement is disabled."
                )
                return
            raise RuntimeError("POLYGON_WALLET_PRIVATE_KEY is required when DRY_RUN=false")

        creds = ApiCreds(
            api_key=settings.polymarket_api_key,
            api_secret=settings.polymarket_api_secret,
            api_passphrase=settings.polymarket_api_passphrase,
        )
        self._client = ClobClient(
            host=POLYMARKET_HOST,
            chain_id=POLYGON,
            key=settings.polygon_wallet_private_key,
            creds=creds,
        )
        logger.info("Connected to Polymarket CLOB")

    @property
    def client(self) -> ClobClient:
        if self._client is None:
            raise RuntimeError("Not connected. Call connect() first.")
        return self._client

    def get_markets(self, next_cursor: str = "MA==") -> dict:
        """Fetch active markets only. Uses MA== (offset 0) as default cursor."""
        from py_clob_client.http_helpers.helpers import get as clob_get
        url = f"{POLYMARKET_HOST}/markets?next_cursor={next_cursor}&active=true"
        return clob_get(url)

    def get_market(self, condition_id: str) -> dict:
        return self.client.get_market(condition_id)

    def get_orderbook(self, token_id: str) -> dict:
        return self.client.get_order_book(token_id)

    def place_limit_order(
        self,
        token_id: str,
        price: float,
        size: float,
        side: str = BUY,
    ) -> dict | None:
        if settings.dry_run:
            logger.info(
                "[DRY RUN] Would place %s order: token=%s price=%.4f size=%.2f USDC",
                side,
                token_id,
                price,
                size,
            )
            return None

        order_args = OrderArgs(
            price=price,
            size=size,
            side=side,
            token_id=token_id,
        )
        resp = self.client.create_and_post_order(order_args)
        logger.info("Order placed: %s", resp)
        return resp

    def cancel_order(self, order_id: str) -> dict:
        return self.client.cancel(order_id)

    def get_positions(self) -> list[dict]:
        return self.client.get_positions()

    def get_balance(self) -> float:
        """Return USDC balance."""
        resp = self.client.get_balance_allowance()
        return float(resp.get("balance", 0)) / 1e6  # USDC has 6 decimals


poly_client = PolyClobClient()
