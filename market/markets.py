"""
Market discovery: maps Sportradar event IDs to Polymarket market/token IDs.

Polymarket markets are condition IDs (UMA protocol).
We fetch open sports markets, parse team names, fuzzy-match to Sportradar events.
"""

import logging
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from difflib import SequenceMatcher

import httpx

logger = logging.getLogger(__name__)

GAMMA_API = "https://gamma-api.polymarket.com/markets"

# Game-level market patterns — Polymarket names them "Team A vs. Team B"
GAME_VS_PATTERN = re.compile(r"\bvs\.?\s", re.IGNORECASE)
SPORTS_PREFIXES = ("nba:", "nfl:", "nhl:", "mlb:", "epl:", "ncaab:", "ncaaf:", "nba - ", "nfl - ")
SPORTS_KEYWORDS = [
    "win", "champion", "score", "match", "game", "vs", "beat",
    "playoff", "final", "semi-final", "quarter-final",
]


@dataclass
class MarketInfo:
    condition_id: str           # Polymarket condition ID
    question: str               # e.g. "Will Manchester City win vs Arsenal?"
    token_id_yes: str           # Token ID for YES outcome
    token_id_no: str            # Token ID for NO outcome
    home_team: str = ""
    away_team: str = ""
    sport_hint: str = ""
    end_date_iso: str = ""
    tags: list[str] = field(default_factory=list)


class MarketRegistry:
    def __init__(self) -> None:
        self._markets: list[MarketInfo] = []
        # event_id → token_id for the favored/home outcome (YES token)
        self._event_to_token: dict[str, str] = {}

    async def refresh(self) -> None:
        """
        Fetch active game-level sports markets from Polymarket's Gamma API.

        Uses targeted queries instead of paginating all 500k+ markets:
        - active=true, closed=false
        - Ending within the next 48 hours (game markets resolve same-day)
        - Sorted by 24hr CLOB volume descending
        """
        logger.info("Refreshing Polymarket sports markets via Gamma API...")
        now = datetime.now(timezone.utc)
        end_max = (now + timedelta(hours=48)).strftime("%Y-%m-%dT%H:%M:%SZ")

        params = {
            "active": "true",
            "closed": "false",
            "limit": 500,
            "order": "volume24hrClob",
            "ascending": "false",
            "end_date_max": end_max,
        }

        try:
            async with httpx.AsyncClient(timeout=15) as client:
                resp = await client.get(GAMMA_API, params=params)
                resp.raise_for_status()
                raw_markets = resp.json()
        except Exception as exc:
            logger.error("Gamma API fetch failed: %s", exc)
            return

        if not isinstance(raw_markets, list):
            logger.error("Unexpected Gamma API response: %s", type(raw_markets))
            return

        sports_markets = [m for m in raw_markets if _is_sports_market(m)]
        self._markets = [_parse_gamma_market(m) for m in sports_markets]
        self._markets = [m for m in self._markets if m.token_id_yes]  # drop unparseable
        logger.info("Loaded %d sports markets (from %d active markets ending in 48h)",
                    len(self._markets), len(raw_markets))

        # Subscribe orderbook to all relevant token IDs
        token_ids = []
        for m in self._markets:
            if m.token_id_yes:
                token_ids.append(m.token_id_yes)
            if m.token_id_no:
                token_ids.append(m.token_id_no)

        if token_ids:
            from market.orderbook import orderbook
            await orderbook.subscribe(token_ids)

    def resolve(self, event_id: str, home_team: str, away_team: str) -> MarketInfo | None:
        """Find the best-matching Polymarket market for a Sportradar event."""
        # Check cache first
        if event_id in self._event_to_token:
            condition_id = self._event_to_token[event_id]
            for m in self._markets:
                if m.condition_id == condition_id:
                    return m

        best_match = None
        best_score = 0.0

        for market in self._markets:
            score = _match_score(market, home_team, away_team)
            if score > best_score and score > 0.6:
                best_score = score
                best_match = market

        if best_match:
            self._event_to_token[event_id] = best_match.condition_id
            logger.info(
                "Matched event %s → '%s' (score=%.2f)",
                event_id,
                best_match.question,
                best_score,
            )

        return best_match

    def all_markets(self) -> list[MarketInfo]:
        return self._markets


SPORTS_TAG_NAMES = {"sports", "soccer", "nba", "nfl", "nhl", "mlb", "football", "basketball"}


def _parse_gamma_market(raw: dict) -> MarketInfo:
    """Parse a market from the Gamma API response format."""
    import json as _json

    # clobTokenIds is a JSON-encoded array of strings, or already a list
    clob_ids = raw.get("clobTokenIds", "[]")
    if isinstance(clob_ids, str):
        try:
            clob_ids = _json.loads(clob_ids)
        except Exception:
            clob_ids = []

    outcomes = raw.get("outcomes", "[]")
    if isinstance(outcomes, str):
        try:
            outcomes = _json.loads(outcomes)
        except Exception:
            outcomes = []

    # Map outcomes to token IDs — outcomes list matches clobTokenIds order
    token_yes = ""
    token_no = ""
    for i, outcome in enumerate(outcomes):
        if i < len(clob_ids):
            if outcome.lower() == "yes":
                token_yes = clob_ids[i]
            elif outcome.lower() == "no":
                token_no = clob_ids[i]

    tags = [t.get("label", t) if isinstance(t, dict) else str(t)
            for t in (raw.get("tags") or [])]

    question = raw.get("question", "")
    home, away = _extract_teams(question)

    return MarketInfo(
        condition_id=raw.get("conditionId", ""),
        question=question,
        token_id_yes=token_yes,
        token_id_no=token_no,
        home_team=home,
        away_team=away,
        end_date_iso=raw.get("endDateIso", ""),
        tags=tags,
    )


def _is_sports_market(raw: dict) -> bool:
    question = (raw.get("question") or "")
    # Game markets: "Jazz vs. Wizards", "NBA: Lakers vs Celtics"
    if GAME_VS_PATTERN.search(question):
        return True
    q_lower = question.lower()
    if any(q_lower.startswith(p) for p in SPORTS_PREFIXES):
        return True
    # Tag-based (tags are strings in CLOB format, dicts with 'label' in Gamma)
    raw_tags = raw.get("tags") or []
    for t in raw_tags:
        label = t.get("label", "") if isinstance(t, dict) else str(t)
        if label.lower() in SPORTS_TAG_NAMES:
            return True
    return False


def _parse_market(raw: dict) -> MarketInfo:
    tokens = raw.get("tokens", [])
    token_yes = next((t["token_id"] for t in tokens if t.get("outcome") == "Yes"), "")
    token_no = next((t["token_id"] for t in tokens if t.get("outcome") == "No"), "")
    tags = [t for t in (raw.get("tags") or []) if isinstance(t, str)]

    # Try to extract team names from question
    question = raw.get("question", "")
    home, away = _extract_teams(question)

    return MarketInfo(
        condition_id=raw.get("condition_id", ""),
        question=question,
        token_id_yes=token_yes,
        token_id_no=token_no,
        home_team=home,
        away_team=away,
        end_date_iso=raw.get("end_date_iso", ""),
        tags=tags,
    )


def _extract_teams(question: str) -> tuple[str, str]:
    patterns = [
        # "Jazz vs. Wizards" or "Team A vs Team B" (Gamma game markets)
        r"^(.+?)\s+vs\.?\s+(.+?)(?:\s*[-:|].*)?$",
        # "Will X win vs Y?"
        r"Will (.+?) (?:win|beat|defeat) (?:vs?\.?\s*)?(.+?)[\?\.]",
    ]
    for pattern in patterns:
        m = re.search(pattern, question, re.IGNORECASE)
        if m:
            return m.group(1).strip(), m.group(2).strip()
    return "", ""


def _match_score(market: MarketInfo, home_team: str, away_team: str) -> float:
    if not market.home_team or not market.away_team:
        # Fall back to question string match
        q = market.question.lower()
        h_score = SequenceMatcher(None, home_team.lower(), q).ratio()
        a_score = SequenceMatcher(None, away_team.lower(), q).ratio()
        return (h_score + a_score) / 2

    h_score = SequenceMatcher(None, home_team.lower(), market.home_team.lower()).ratio()
    a_score = SequenceMatcher(None, away_team.lower(), market.away_team.lower()).ratio()
    return (h_score + a_score) / 2


registry = MarketRegistry()
