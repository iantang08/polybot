from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum


class Sport(str, Enum):
    SOCCER = "soccer"
    NBA = "nba"
    NFL = "nfl"
    NHL = "nhl"
    MLB = "mlb"
    TENNIS = "tennis"


class GameStatus(str, Enum):
    NOT_STARTED = "not_started"
    IN_PROGRESS = "in_progress"
    HALFTIME = "halftime"
    FINISHED = "finished"
    POSTPONED = "postponed"


@dataclass
class GameState:
    event_id: str               # Sportradar event ID
    sport: Sport
    home_team: str
    away_team: str
    home_score: int
    away_score: int
    clock: str                  # e.g. "72:34" for soccer, "Q3 8:22" for NBA
    period: int                 # Current period/half/quarter/inning
    status: GameStatus
    received_at: datetime = field(default_factory=datetime.utcnow)

    # Optional sport-specific fields
    home_team_id: str = ""
    away_team_id: str = ""
    venue: str = ""
    competition: str = ""       # League/tournament name

    def score_diff(self) -> int:
        return self.home_score - self.away_score

    def total_score(self) -> int:
        return self.home_score + self.away_score

    def is_live(self) -> bool:
        return self.status == GameStatus.IN_PROGRESS

    def __repr__(self) -> str:
        return (
            f"GameState({self.sport.value} | {self.home_team} {self.home_score}-"
            f"{self.away_score} {self.away_team} | {self.clock} | {self.status.value})"
        )


@dataclass
class ScoreEvent:
    """Fired when a score change is detected."""
    game_state: GameState
    previous_home_score: int
    previous_away_score: int
    scoring_team: str           # "home" or "away"
    event_type: str             # e.g. "goal", "touchdown", "basket"
    detected_at: datetime = field(default_factory=datetime.utcnow)

    @property
    def latency_ms(self) -> float:
        delta = self.detected_at - self.game_state.received_at
        return delta.total_seconds() * 1000
