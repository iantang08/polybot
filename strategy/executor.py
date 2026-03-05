"""
Order executor: places limit orders aggressively on Polymarket CLOB.

Strategy: buy YES tokens at best_ask + AGGRESSION to maximize fill probability.
In DRY_RUN mode, only logs the intended order.
"""

import logging
from datetime import datetime
from dataclasses import dataclass

from py_clob_client.order_builder.constants import BUY, SELL

from config.settings import settings
from market.clob_client import poly_client
from market.markets import MarketInfo
from utils.metrics import record_latency

logger = logging.getLogger(__name__)


@dataclass
class OrderResult:
    market: MarketInfo
    token_id: str
    side: str
    price: float
    size_usdc: float
    order_id: str | None
    submitted_at: datetime
    dry_run: bool


class Executor:
    async def buy_yes(
        self,
        market: MarketInfo,
        price: float,
        size_usdc: float,
        signal_time: datetime,
    ) -> OrderResult | None:
        """Place an aggressive limit buy on the YES token."""
        token_id = market.token_id_yes
        if not token_id:
            logger.warning("No YES token for market: %s", market.question)
            return None

        # Aggressive price: slightly above current ask to ensure fill
        exec_price = min(price + settings.order_aggression, 0.99)
        submitted_at = datetime.utcnow()

        record_latency("signal_to_order_ms", signal_time, submitted_at)

        resp = poly_client.place_limit_order(
            token_id=token_id,
            price=exec_price,
            size=size_usdc,
            side=BUY,
        )

        order_id = resp.get("orderID") if resp else None

        result = OrderResult(
            market=market,
            token_id=token_id,
            side=BUY,
            price=exec_price,
            size_usdc=size_usdc,
            order_id=order_id,
            submitted_at=submitted_at,
            dry_run=settings.dry_run,
        )

        if not settings.dry_run:
            logger.info(
                "ORDER PLACED: %s | price=%.4f | size=%.2f USDC | id=%s",
                market.question,
                exec_price,
                size_usdc,
                order_id,
            )

        return result

    async def sell(
        self,
        market: MarketInfo,
        token_id: str,
        price: float,
        size_usdc: float,
    ) -> OrderResult | None:
        """Exit a position by selling tokens."""
        if not token_id:
            return None

        # Sell slightly below best bid to ensure fill
        exec_price = max(price - settings.order_aggression, 0.01)

        resp = poly_client.place_limit_order(
            token_id=token_id,
            price=exec_price,
            size=size_usdc,
            side=SELL,
        )

        order_id = resp.get("orderID") if resp else None

        result = OrderResult(
            market=market,
            token_id=token_id,
            side=SELL,
            price=exec_price,
            size_usdc=size_usdc,
            order_id=order_id,
            submitted_at=datetime.utcnow(),
            dry_run=settings.dry_run,
        )

        logger.info(
            "SELL: %s | price=%.4f | size=%.2f USDC | id=%s",
            market.question,
            exec_price,
            size_usdc,
            order_id,
        )
        return result


executor = Executor()
