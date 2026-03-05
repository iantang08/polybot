"""
Polybot main entrypoint.

Spins up all async tasks:
  1. Sportradar feed — stream real-time game states
  2. Orderbook — stream Polymarket CLOB prices
  3. Market registry refresh — discover sports markets
  4. Position manager monitor — auto-exit stale positions
  5. Dashboard — FastAPI server (optional)
"""

import asyncio
import logging
import signal

import uvicorn

from config.settings import settings
from feeds.base import BaseFeed
from market.clob_client import poly_client
from market.orderbook import orderbook
from market.markets import registry
from strategy.arbitrage import arb_engine
from strategy.position_manager import position_manager
from utils.logger import setup_logging

setup_logging()
logger = logging.getLogger(__name__)

MARKET_REFRESH_INTERVAL_SECONDS = 300  # Refresh market list every 5 min


async def market_refresh_loop() -> None:
    while True:
        try:
            await registry.refresh()
        except Exception as exc:
            logger.error("Market refresh failed: %s", exc)
        await asyncio.sleep(MARKET_REFRESH_INTERVAL_SECONDS)


def build_feed() -> BaseFeed:
    if settings.feed_type == "sportradar":
        from feeds.sportradar import SportradarFeed
        logger.info("Feed: Sportradar Push (stadium-direct, ~1-2s delay)")
        return SportradarFeed()
    from feeds.espn import ESPNFeed
    logger.info("Feed: ESPN polling (free, ~30-60s delay — dev/validation mode)")
    return ESPNFeed()


async def feed_loop(feed: BaseFeed) -> None:
    await feed.connect()
    async for game_state in feed.stream():
        pass  # Score callbacks are dispatched internally via feed.on_score


async def run_dashboard() -> None:
    from dashboard.app import app
    config = uvicorn.Config(app, host="0.0.0.0", port=8080, log_level="warning")
    server = uvicorn.Server(config)
    await server.serve()


async def main() -> None:
    logger.info("=" * 60)
    logger.info("Polybot starting | DRY_RUN=%s", settings.dry_run)
    logger.info("Min edge: %.1f%% | Max position: %.1f%% | Daily loss limit: %.1f%%",
                settings.min_edge_threshold * 100,
                settings.max_position_pct * 100,
                settings.max_daily_loss_pct * 100)
    logger.info("=" * 60)

    # Connect to Polymarket CLOB
    poly_client.connect()

    # Set up feed (ESPN or Sportradar based on FEED_TYPE env var)
    feed = build_feed()
    feed.on_score(arb_engine.on_score_event)

    # Run all tasks concurrently
    tasks = [
        asyncio.create_task(market_refresh_loop(), name="market-refresh"),
        asyncio.create_task(orderbook.run(), name="orderbook"),
        asyncio.create_task(feed_loop(feed), name="sports-feed"),
        asyncio.create_task(position_manager.monitor(), name="position-monitor"),
        asyncio.create_task(run_dashboard(), name="dashboard"),
    ]

    logger.info("All tasks started. Bot is live.")

    def handle_shutdown(sig, frame):
        logger.info("Shutdown signal received.")
        for task in tasks:
            task.cancel()

    signal.signal(signal.SIGINT, handle_shutdown)
    signal.signal(signal.SIGTERM, handle_shutdown)

    try:
        await asyncio.gather(*tasks)
    except asyncio.CancelledError:
        logger.info("Polybot shut down cleanly.")
    finally:
        await feed.disconnect()


if __name__ == "__main__":
    asyncio.run(main())
