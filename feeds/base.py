from abc import ABC, abstractmethod
from collections.abc import AsyncIterator
from .game_state import GameState


class BaseFeed(ABC):
    """Abstract interface for sports data feeds."""

    @abstractmethod
    async def connect(self) -> None:
        """Establish connection to the feed."""

    @abstractmethod
    async def disconnect(self) -> None:
        """Close the feed connection."""

    @abstractmethod
    def stream(self) -> AsyncIterator[GameState]:
        """Yield parsed GameState objects as events arrive."""

    @abstractmethod
    async def health_check(self) -> bool:
        """Return True if feed is connected and healthy."""
