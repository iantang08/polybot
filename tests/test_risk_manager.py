import pytest
from unittest.mock import patch
from strategy.risk_manager import RiskManager


@pytest.fixture
def rm():
    return RiskManager()


class TestRiskManager:
    def test_can_trade_by_default(self, rm):
        assert rm.can_trade("event-1") is True

    def test_halted_after_daily_loss_limit(self, rm):
        # Simulate hitting the daily loss limit
        rm._daily_pnl = -200.0  # $200 loss on $1000 bankroll = 20% > 15% limit
        assert rm.can_trade("event-1") is False
        assert rm._halted is True

    def test_cooldown_blocks_rapid_retrade(self, rm):
        rm.record_fill("event-1")
        # Immediately after fill, should be in cooldown
        assert rm.can_trade("event-1") is False

    def test_different_event_not_affected_by_cooldown(self, rm):
        rm.record_fill("event-1")
        assert rm.can_trade("event-2") is True

    def test_position_size_capped_at_max_pct(self, rm):
        # Edge of 0.50 → fraction = 0.25, but max is 0.03 of $1000 = $30
        size = rm.size_position(edge=0.50, bankroll=1000.0)
        assert size <= 30.0

    def test_position_size_proportional_to_edge(self, rm):
        small = rm.size_position(edge=0.05, bankroll=1000.0)
        large = rm.size_position(edge=0.20, bankroll=1000.0)
        assert large > small

    def test_reset_halt(self, rm):
        rm._halted = True
        rm.reset_halt()
        assert rm._halted is False
        assert rm.can_trade("event-1") is True
