"""
Risk manager: controls position sizing and enforces loss limits.

Rules:
- Max single trade: MAX_POSITION_PCT * bankroll
- Max daily loss: MAX_DAILY_LOSS_PCT * bankroll → hard stop
- Per-event cooldown: EVENT_COOLDOWN_SECONDS after any fill
"""

import logging
from datetime import datetime, date

from config.settings import settings

logger = logging.getLogger(__name__)


class RiskManager:
    def __init__(self) -> None:
        self._daily_pnl: float = 0.0
        self._daily_reset_date: date = date.today()
        self._event_cooldowns: dict[str, datetime] = {}  # event_id → last trade time
        self._halted = False

    def size_position(self, edge: float, bankroll: float | None = None) -> float:
        """
        Kelly-inspired position sizing, capped at MAX_POSITION_PCT.
        edge: probability advantage (e.g. 0.15 = 15%)
        Returns size in USDC.
        """
        bk = bankroll or settings.bankroll_usdc
        # Simple fraction: size proportional to edge, capped
        fraction = min(edge * 0.5, settings.max_position_pct)
        return round(bk * fraction, 2)

    def can_trade(self, event_id: str) -> bool:
        if self._halted:
            logger.warning("Trading halted — daily loss limit hit")
            return False

        self._reset_daily_if_needed()

        if self._daily_pnl < -abs(settings.max_daily_loss_pct * settings.bankroll_usdc):
            logger.warning(
                "Daily loss limit reached: %.2f USDC. Halting.", self._daily_pnl
            )
            self._halted = True
            return False

        cooldown_until = self._event_cooldowns.get(event_id)
        if cooldown_until:
            delta = (datetime.utcnow() - cooldown_until).total_seconds()
            if delta < settings.event_cooldown_seconds:
                logger.debug("Event %s in cooldown (%.1fs remaining)", event_id, settings.event_cooldown_seconds - delta)
                return False

        return True

    def record_fill(self, event_id: str, pnl_estimate: float = 0.0) -> None:
        """Call after a fill is confirmed."""
        self._event_cooldowns[event_id] = datetime.utcnow()
        self._daily_pnl += pnl_estimate
        self._reset_daily_if_needed()

    def record_closed_position(self, realized_pnl: float) -> None:
        self._daily_pnl += realized_pnl
        logger.info("Position closed. P&L: %.2f USDC | Daily P&L: %.2f USDC", realized_pnl, self._daily_pnl)

    def daily_pnl(self) -> float:
        self._reset_daily_if_needed()
        return self._daily_pnl

    def reset_halt(self) -> None:
        """Manually resume trading (e.g. after depositing more capital)."""
        self._halted = False
        self._daily_pnl = 0.0
        logger.info("Trading halt reset manually.")

    def _reset_daily_if_needed(self) -> None:
        today = date.today()
        if today != self._daily_reset_date:
            logger.info("New day — resetting daily P&L (was %.2f USDC)", self._daily_pnl)
            self._daily_pnl = 0.0
            self._daily_reset_date = today
            self._halted = False


risk_manager = RiskManager()
