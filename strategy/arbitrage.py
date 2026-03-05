"""
Core arbitrage signal detector.

On every ScoreEvent from Sportradar:
1. Estimate real win probability from game state
2. Compare to current Polymarket mid price
3. If edge > threshold → size position → execute
"""

import logging
from datetime import datetime

from config.settings import settings
from feeds.game_state import ScoreEvent
from market.markets import registry, MarketInfo
from market.orderbook import orderbook
from market.price_model import estimate_win_prob
from strategy.executor import executor, OrderResult
from strategy.position_manager import position_manager, Position
from strategy.risk_manager import risk_manager
from utils.metrics import record_latency

logger = logging.getLogger(__name__)


class ArbitrageEngine:
    async def on_score_event(self, score_event: ScoreEvent) -> None:
        signal_time = datetime.utcnow()
        gs = score_event.game_state

        record_latency("feed_to_signal_ms", gs.received_at, signal_time)

        # 1. Find the matching Polymarket market
        market = registry.resolve(gs.event_id, gs.home_team, gs.away_team)
        if market is None:
            logger.debug("No Polymarket market found for event %s", gs.event_id)
            return

        # 2. Get real probability from game state
        real_prob = estimate_win_prob(gs)
        if real_prob is None:
            return

        # 3. Get current market mid price (YES token)
        token_id = market.token_id_yes
        market_mid = orderbook.mid_price(token_id)
        if market_mid is None:
            logger.debug("No orderbook data for token %s", token_id)
            return

        edge = real_prob - market_mid

        logger.info(
            "SIGNAL CHECK: %s | real_prob=%.3f | market_mid=%.3f | edge=%.3f",
            gs,
            real_prob,
            market_mid,
            edge,
        )

        # 4. Check if edge is large enough and we're allowed to trade
        if abs(edge) < settings.min_edge_threshold:
            return

        if not risk_manager.can_trade(gs.event_id):
            return

        # 5. Determine direction and size
        is_yes = edge > 0  # buy YES if home team is underpriced
        if not is_yes:
            # Check if away team YES token (home team NO) has edge
            away_edge = -edge
            if away_edge < settings.min_edge_threshold:
                return
            token_id = market.token_id_no
            market_mid = orderbook.mid_price(token_id) or market_mid
            real_prob_for_trade = 1 - real_prob
        else:
            real_prob_for_trade = real_prob

        size = risk_manager.size_position(abs(edge))
        if size < 1.0:  # Minimum $1 trade
            return

        logger.info(
            "EDGE DETECTED: %s | edge=%.3f | side=%s | size=%.2f USDC",
            market.question,
            abs(edge),
            "YES" if is_yes else "NO",
            size,
        )

        # 6. Execute
        result = await executor.buy_yes(
            market=market,
            price=market_mid,
            size_usdc=size,
            signal_time=signal_time,
        )

        if result:
            risk_manager.record_fill(gs.event_id)
            position_manager.add_position(
                Position(
                    market=market,
                    token_id=token_id,
                    entry_price=result.price,
                    size_usdc=size,
                    entered_at=result.submitted_at,
                    event_id=gs.event_id,
                    entry_real_prob=real_prob_for_trade,
                    is_yes=is_yes,
                )
            )


arb_engine = ArbitrageEngine()
