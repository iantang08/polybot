"""
Position manager: tracks open positions and auto-exits when market corrects.

Exit logic: when market mid approaches real_prob (within EXIT_THRESHOLD),
the edge is gone — sell to realize profit.
"""

import logging
from dataclasses import dataclass, field
from datetime import datetime

from market.markets import MarketInfo
from market.orderbook import orderbook
from market.price_model import estimate_win_prob
from strategy.executor import executor
from strategy.risk_manager import risk_manager

logger = logging.getLogger(__name__)

EXIT_THRESHOLD = 0.03  # Exit when market has corrected to within 3% of real prob
MAX_HOLD_SECONDS = 120  # Force exit after 2 min regardless


@dataclass
class Position:
    market: MarketInfo
    token_id: str
    entry_price: float
    size_usdc: float
    entered_at: datetime
    event_id: str
    entry_real_prob: float
    is_yes: bool = True

    def age_seconds(self) -> float:
        return (datetime.utcnow() - self.entered_at).total_seconds()

    def unrealized_pnl(self, current_price: float) -> float:
        return (current_price - self.entry_price) * (self.size_usdc / self.entry_price)


class PositionManager:
    def __init__(self) -> None:
        self._positions: dict[str, Position] = {}  # token_id → Position

    def add_position(self, position: Position) -> None:
        self._positions[position.token_id] = position
        logger.info(
            "Position opened: %s | entry=%.4f | size=%.2f USDC",
            position.market.question,
            position.entry_price,
            position.size_usdc,
        )

    async def monitor(self) -> None:
        """Background loop: check all open positions for exit conditions."""
        import asyncio
        while True:
            await self._check_exits()
            await asyncio.sleep(0.5)  # Check every 500ms

    async def _check_exits(self) -> None:
        to_close = []

        for token_id, pos in self._positions.items():
            current_mid = orderbook.mid_price(token_id)
            if current_mid is None:
                continue

            age = pos.age_seconds()
            should_exit = False
            reason = ""

            # Exit if market has corrected toward real probability
            gap = abs(current_mid - pos.entry_real_prob)
            if gap < EXIT_THRESHOLD:
                should_exit = True
                reason = f"market corrected (gap={gap:.3f})"

            # Force exit after MAX_HOLD_SECONDS
            if age > MAX_HOLD_SECONDS:
                should_exit = True
                reason = f"max hold time ({age:.0f}s)"

            if should_exit:
                pnl = pos.unrealized_pnl(current_mid)
                logger.info(
                    "Closing position: %s | reason=%s | pnl=%.2f USDC",
                    pos.market.question,
                    reason,
                    pnl,
                )
                to_close.append((token_id, pos, current_mid, pnl))

        for token_id, pos, exit_price, pnl in to_close:
            await executor.sell(
                market=pos.market,
                token_id=token_id,
                price=exit_price,
                size_usdc=pos.size_usdc,
            )
            risk_manager.record_closed_position(pnl)
            del self._positions[token_id]

    def open_count(self) -> int:
        return len(self._positions)

    def all_positions(self) -> list[Position]:
        return list(self._positions.values())


position_manager = PositionManager()
