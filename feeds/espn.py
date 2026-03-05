"""
ESPN hidden public API polling feed.

Free, no API key required. Covers NFL, NBA, soccer, MLB, NHL.
Polling-based (~30-60s data delay) — use for pipeline validation only.
For real trading edge, swap to SportradarFeed (stadium-direct, ~1-2s).

Endpoints: https://site.api.espn.com/apis/site/v2/sports/{sport}/{league}/scoreboard
"""

import asyncio
import logging
from collections.abc import AsyncIterator
from datetime import datetime

import aiohttp

from config.settings import settings
from .base import BaseFeed
from .game_state import GameState, GameStatus, ScoreEvent, Sport

logger = logging.getLogger(__name__)

# (sport_enum, league_slug) — driven by markets.yaml enabled sports
ESPN_ENDPOINTS: list[tuple[Sport, str, str]] = [
    (Sport.NFL,    "football",   "nfl"),
    (Sport.NBA,    "basketball", "nba"),
    (Sport.MLB,    "baseball",   "mlb"),
    (Sport.NHL,    "hockey",     "nhl"),
    (Sport.SOCCER, "soccer",     "eng.1"),           # EPL
    (Sport.SOCCER, "soccer",     "esp.1"),           # La Liga
    (Sport.SOCCER, "soccer",     "UEFA.CHAMPIONS"),  # UCL
    (Sport.SOCCER, "soccer",     "usa.1"),           # MLS
]

ESPN_BASE = "https://site.api.espn.com/apis/site/v2/sports"


def _endpoint_url(sport_path: str, league: str) -> str:
    return f"{ESPN_BASE}/{sport_path}/{league}/scoreboard"


class ESPNFeed(BaseFeed):
    def __init__(self) -> None:
        self._running = False
        self._session: aiohttp.ClientSession | None = None
        self._game_states: dict[str, GameState] = {}  # event_id → last known state
        self._score_callbacks: list = []
        self._last_poll_ok = False

    def on_score(self, callback) -> None:
        """Register a callback to be called on each ScoreEvent."""
        self._score_callbacks.append(callback)

    async def connect(self) -> None:
        self._session = aiohttp.ClientSession(
            headers={"User-Agent": "Mozilla/5.0"},
            timeout=aiohttp.ClientTimeout(total=10),
        )
        self._running = True
        logger.info("ESPNFeed ready (polling every %.0fs)", settings.espn_poll_interval_seconds)

    async def disconnect(self) -> None:
        self._running = False
        if self._session:
            await self._session.close()
            self._session = None
        logger.info("ESPNFeed disconnected")

    async def health_check(self) -> bool:
        return self._running and self._last_poll_ok

    async def stream(self) -> AsyncIterator[GameState]:
        if not self._session:
            raise RuntimeError("Not connected. Call connect() first.")

        while self._running:
            poll_start = datetime.utcnow()
            results = await self._poll_all()
            self._last_poll_ok = True

            for game_state in results:
                prev = self._game_states.get(game_state.event_id)
                self._game_states[game_state.event_id] = game_state

                if prev and game_state.is_live() and (
                    game_state.home_score != prev.home_score
                    or game_state.away_score != prev.away_score
                ):
                    scoring_team = "home" if game_state.home_score > prev.home_score else "away"
                    score_event = ScoreEvent(
                        game_state=game_state,
                        previous_home_score=prev.home_score,
                        previous_away_score=prev.away_score,
                        scoring_team=scoring_team,
                        event_type="score_change",
                        detected_at=datetime.utcnow(),
                    )
                    logger.info(
                        "SCORE CHANGE [ESPN]: %s | latency=%.1fms",
                        game_state,
                        score_event.latency_ms,
                    )
                    for cb in self._score_callbacks:
                        asyncio.create_task(cb(score_event))

                yield game_state

            # Sleep for remaining interval
            elapsed = (datetime.utcnow() - poll_start).total_seconds()
            sleep_for = max(0.0, settings.espn_poll_interval_seconds - elapsed)
            await asyncio.sleep(sleep_for)

    async def _poll_all(self) -> list[GameState]:
        """Fetch all ESPN endpoints concurrently."""
        tasks = [
            self._fetch_scoreboard(sport, sport_path, league)
            for sport, sport_path, league in ESPN_ENDPOINTS
        ]
        results = await asyncio.gather(*tasks, return_exceptions=True)
        games: list[GameState] = []
        for r in results:
            if isinstance(r, list):
                games.extend(r)
            elif isinstance(r, Exception):
                logger.debug("ESPN fetch error: %s", r)
                self._last_poll_ok = False
        return games

    async def _fetch_scoreboard(
        self, sport: Sport, sport_path: str, league: str
    ) -> list[GameState]:
        url = _endpoint_url(sport_path, league)
        received_at = datetime.utcnow()
        async with self._session.get(url) as resp:
            resp.raise_for_status()
            data = await resp.json()

        games = []
        for event in data.get("events", []):
            gs = _parse_event(event, sport, league, received_at)
            if gs:
                games.append(gs)
        return games


# ---------------------------------------------------------------------------
# Parsing helpers
# ---------------------------------------------------------------------------

def _parse_event(
    event: dict, sport: Sport, league: str, received_at: datetime
) -> GameState | None:
    try:
        competitions = event.get("competitions", [])
        if not competitions:
            return None
        comp = competitions[0]

        status = _parse_status(comp.get("status", {}))
        competitors = comp.get("competitors", [])
        home = next((c for c in competitors if c.get("homeAway") == "home"), None)
        away = next((c for c in competitors if c.get("homeAway") == "away"), None)
        if not home or not away:
            return None

        status_info = comp.get("status", {})
        period = int(status_info.get("period", 1))
        clock = status_info.get("displayClock", "0:00")

        venue_info = comp.get("venue", {})

        return GameState(
            event_id=f"espn_{event['id']}",
            sport=sport,
            home_team=home["team"].get("displayName", ""),
            away_team=away["team"].get("displayName", ""),
            home_score=int(home.get("score", 0) or 0),
            away_score=int(away.get("score", 0) or 0),
            clock=clock,
            period=period,
            status=status,
            home_team_id=home["team"].get("id", ""),
            away_team_id=away["team"].get("id", ""),
            venue=venue_info.get("fullName", ""),
            competition=league,
            received_at=received_at,
        )
    except Exception as exc:
        logger.debug("ESPN parse error: %s — %s", exc, event.get("id"))
        return None


def _parse_status(status: dict) -> GameStatus:
    type_info = status.get("type", {})
    state = type_info.get("state", "pre")
    name = type_info.get("name", "")

    if "HALFTIME" in name:
        return GameStatus.HALFTIME
    mapping = {
        "pre": GameStatus.NOT_STARTED,
        "in": GameStatus.IN_PROGRESS,
        "post": GameStatus.FINISHED,
    }
    return mapping.get(state, GameStatus.NOT_STARTED)
