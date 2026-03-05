"""
Live Polymarket CLOB orderbook via WebSocket.

Maintains an in-memory dict: token_id → {bid, ask, mid}
Updated in real time as market prices change.
"""

import asyncio
import json
import logging
from dataclasses import dataclass
from datetime import datetime

import websockets
from websockets.exceptions import ConnectionClosed

logger = logging.getLogger(__name__)

CLOB_WS_URL = "wss://ws-subscriptions-clob.polymarket.com/ws/market"


@dataclass
class BookLevel:
    bid: float
    ask: float
    mid: float
    last_updated: datetime


class LiveOrderbook:
    def __init__(self) -> None:
        self._book: dict[str, BookLevel] = {}  # token_id → BookLevel
        self._subscribed_tokens: set[str] = set()
        self._ws = None
        self._connected = False

    def mid_price(self, token_id: str) -> float | None:
        level = self._book.get(token_id)
        return level.mid if level else None

    def best_ask(self, token_id: str) -> float | None:
        level = self._book.get(token_id)
        return level.ask if level else None

    def best_bid(self, token_id: str) -> float | None:
        level = self._book.get(token_id)
        return level.bid if level else None

    def get_level(self, token_id: str) -> BookLevel | None:
        return self._book.get(token_id)

    async def subscribe(self, token_ids: list[str]) -> None:
        self._subscribed_tokens.update(token_ids)
        if self._ws and self._connected:
            await self._send_subscription(token_ids)

    async def _send_subscription(self, token_ids: list[str]) -> None:
        msg = {
            "auth": {},
            "type": "Market",
            "assets_ids": token_ids,
        }
        await self._ws.send(json.dumps(msg))
        logger.info("Subscribed to %d token orderbooks", len(token_ids))

    async def run(self) -> None:
        while True:
            try:
                async with websockets.connect(CLOB_WS_URL) as ws:
                    self._ws = ws
                    self._connected = True
                    logger.info("Orderbook WebSocket connected")

                    if self._subscribed_tokens:
                        await self._send_subscription(list(self._subscribed_tokens))

                    async for raw in ws:
                        self._handle_message(raw)

            except ConnectionClosed:
                logger.warning("Orderbook WS closed. Reconnecting in 3s...")
                self._connected = False
                await asyncio.sleep(3)
            except Exception as exc:
                logger.error("Orderbook error: %s", exc)
                self._connected = False
                await asyncio.sleep(3)

    def _handle_message(self, raw: str) -> None:
        try:
            events = json.loads(raw)
            if not isinstance(events, list):
                events = [events]

            for event in events:
                asset_id = event.get("asset_id")
                if not asset_id:
                    continue

                # CLOB sends price levels; we use best bid/ask
                bids = sorted(
                    [(float(b["price"]), float(b["size"])) for b in event.get("bids", [])],
                    key=lambda x: x[0],
                    reverse=True,
                )
                asks = sorted(
                    [(float(a["price"]), float(a["size"])) for a in event.get("asks", [])],
                    key=lambda x: x[0],
                )

                if not bids or not asks:
                    continue

                best_bid = bids[0][0]
                best_ask = asks[0][0]
                mid = (best_bid + best_ask) / 2

                self._book[asset_id] = BookLevel(
                    bid=best_bid,
                    ask=best_ask,
                    mid=mid,
                    last_updated=datetime.utcnow(),
                )
        except Exception as exc:
            logger.debug("Orderbook parse error: %s", exc)


orderbook = LiveOrderbook()
