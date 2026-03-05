"""
Sportradar Push API (WebSocket) client.

Sportradar delivers real-time stadium data with ~1-2s delay.
We subscribe to score_change, period_start, and period_end events.

Docs: https://developer.sportradar.com/docs/read/Home
Push feed: wss://push.sportradar.com
"""

import asyncio
import json
import logging
from collections.abc import AsyncIterator
from datetime import datetime

import websockets
from websockets.exceptions import ConnectionClosed

from config.settings import settings
from .base import BaseFeed
from .game_state import GameState, GameStatus, ScoreEvent, Sport

logger = logging.getLogger(__name__)

# Sportradar WebSocket endpoint (adjust per sport/product subscription)
PUSH_BASE_URL = "wss://push.sportradar.com"

SPORT_MAP = {
    "soccer": Sport.SOCCER,
    "basketball": Sport.NBA,
    "american_football": Sport.NFL,
    "ice_hockey": Sport.NHL,
    "baseball": Sport.MLB,
    "tennis": Sport.TENNIS,
}


class SportradarFeed(BaseFeed):
    def __init__(self) -> None:
        self._ws: websockets.WebSocketClientProtocol | None = None
        self._connected = False
        self._game_states: dict[str, GameState] = {}  # event_id → last known state
        self._score_callbacks: list = []

    def on_score(self, callback) -> None:
        """Register a callback to be called on each ScoreEvent."""
        self._score_callbacks.append(callback)

    async def connect(self) -> None:
        url = f"{PUSH_BASE_URL}?api_key={settings.sportradar_api_key}"
        self._ws = await websockets.connect(url, ping_interval=30, ping_timeout=10)
        self._connected = True
        logger.info("Connected to Sportradar Push API")

    async def disconnect(self) -> None:
        if self._ws:
            await self._ws.close()
        self._connected = False
        logger.info("Disconnected from Sportradar Push API")

    async def health_check(self) -> bool:
        return self._connected and self._ws is not None and not self._ws.closed

    async def stream(self) -> AsyncIterator[GameState]:
        if not self._ws:
            raise RuntimeError("Not connected. Call connect() first.")

        while True:
            try:
                raw = await self._ws.recv()
                received_at = datetime.utcnow()
                event = json.loads(raw)

                game_state = self._parse_event(event, received_at)
                if game_state is None:
                    continue

                prev = self._game_states.get(game_state.event_id)
                self._game_states[game_state.event_id] = game_state

                # Detect score change and fire callbacks
                if prev and (
                    game_state.home_score != prev.home_score
                    or game_state.away_score != prev.away_score
                ):
                    scoring_team = "home" if game_state.home_score > prev.home_score else "away"
                    score_event = ScoreEvent(
                        game_state=game_state,
                        previous_home_score=prev.home_score,
                        previous_away_score=prev.away_score,
                        scoring_team=scoring_team,
                        event_type=event.get("event_type", "score_change"),
                        detected_at=datetime.utcnow(),
                    )
                    logger.info(
                        "SCORE CHANGE: %s | latency=%.1fms",
                        game_state,
                        score_event.latency_ms,
                    )
                    for cb in self._score_callbacks:
                        asyncio.create_task(cb(score_event))

                yield game_state

            except ConnectionClosed:
                logger.warning("Sportradar WebSocket closed. Reconnecting in 3s...")
                self._connected = False
                await asyncio.sleep(3)
                await self.connect()
            except Exception as exc:
                logger.error("Feed error: %s", exc)
                await asyncio.sleep(1)

    def _parse_event(self, event: dict, received_at: datetime) -> GameState | None:
        """Parse a raw Sportradar push event into a GameState."""
        try:
            payload = event.get("payload", event)
            sport_str = payload.get("sport", "").lower()
            sport = SPORT_MAP.get(sport_str, Sport.SOCCER)

            home = payload.get("home_team", {})
            away = payload.get("away_team", {})
            score = payload.get("score", {})

            status_str = payload.get("match_status", "in_progress").lower()
            status = _parse_status(status_str)

            return GameState(
                event_id=str(payload.get("event_id", payload.get("match_id", ""))),
                sport=sport,
                home_team=home.get("name", ""),
                away_team=away.get("name", ""),
                home_score=int(score.get("home_score", 0)),
                away_score=int(score.get("away_score", 0)),
                clock=str(payload.get("clock", payload.get("match_time", "0:00"))),
                period=int(payload.get("period", payload.get("half", 1))),
                status=status,
                home_team_id=str(home.get("id", "")),
                away_team_id=str(away.get("id", "")),
                venue=payload.get("venue", {}).get("name", ""),
                competition=payload.get("competition", {}).get("name", ""),
                received_at=received_at,
            )
        except Exception as exc:
            logger.debug("Could not parse event: %s — %s", exc, event)
            return None


def _parse_status(status_str: str) -> GameStatus:
    mapping = {
        "not_started": GameStatus.NOT_STARTED,
        "live": GameStatus.IN_PROGRESS,
        "in_progress": GameStatus.IN_PROGRESS,
        "halftime": GameStatus.HALFTIME,
        "ended": GameStatus.FINISHED,
        "closed": GameStatus.FINISHED,
        "postponed": GameStatus.POSTPONED,
    }
    return mapping.get(status_str, GameStatus.IN_PROGRESS)
