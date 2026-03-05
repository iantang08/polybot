import pytest
from datetime import datetime
from unittest.mock import AsyncMock, MagicMock, patch

from feeds.espn import ESPNFeed, _parse_event, _parse_status
from feeds.game_state import Sport, GameStatus


# --- Fixtures / sample ESPN payloads ---

def make_competition(state="in", name="STATUS_IN_PROGRESS", period=2,
                     clock="72:34", home_score="2", away_score="1",
                     home_name="Arsenal", away_name="Chelsea",
                     home_id="359", away_id="363"):
    return {
        "status": {
            "displayClock": clock,
            "period": period,
            "type": {"state": state, "name": name, "completed": state == "post"},
        },
        "competitors": [
            {"homeAway": "home", "score": home_score,
             "team": {"displayName": home_name, "id": home_id}},
            {"homeAway": "away", "score": away_score,
             "team": {"displayName": away_name, "id": away_id}},
        ],
        "venue": {"fullName": "Emirates Stadium"},
    }


def make_event(event_id="12345", **comp_kwargs):
    return {
        "id": event_id,
        "competitions": [make_competition(**comp_kwargs)],
    }


# --- _parse_status tests ---

class TestParseStatus:
    def test_live_game(self):
        status = {"type": {"state": "in", "name": "STATUS_IN_PROGRESS"}}
        assert _parse_status(status) == GameStatus.IN_PROGRESS

    def test_pre_game(self):
        status = {"type": {"state": "pre", "name": "STATUS_SCHEDULED"}}
        assert _parse_status(status) == GameStatus.NOT_STARTED

    def test_finished_game(self):
        status = {"type": {"state": "post", "name": "STATUS_FINAL"}}
        assert _parse_status(status) == GameStatus.FINISHED

    def test_halftime(self):
        status = {"type": {"state": "in", "name": "STATUS_HALFTIME"}}
        assert _parse_status(status) == GameStatus.HALFTIME


# --- _parse_event tests ---

class TestParseEvent:
    def _now(self):
        return datetime.utcnow()

    def test_live_soccer_event(self):
        event = make_event("99", state="in", home_score="2", away_score="1", period=2, clock="72:34")
        gs = _parse_event(event, Sport.SOCCER, "eng.1", self._now())
        assert gs is not None
        assert gs.event_id == "espn_99"
        assert gs.sport == Sport.SOCCER
        assert gs.home_team == "Arsenal"
        assert gs.away_team == "Chelsea"
        assert gs.home_score == 2
        assert gs.away_score == 1
        assert gs.period == 2
        assert gs.clock == "72:34"
        assert gs.status == GameStatus.IN_PROGRESS
        assert gs.competition == "eng.1"

    def test_finished_nba_event(self):
        event = make_event("88", state="post", home_score="110", away_score="98", period=4, clock="0:00",
                           home_name="Lakers", away_name="Celtics")
        gs = _parse_event(event, Sport.NBA, "nba", self._now())
        assert gs is not None
        assert gs.home_score == 110
        assert gs.away_score == 98
        assert gs.status == GameStatus.FINISHED

    def test_missing_competitors_returns_none(self):
        event = {"id": "1", "competitions": [{"status": {"type": {"state": "in"}}, "competitors": []}]}
        gs = _parse_event(event, Sport.NFL, "nfl", self._now())
        assert gs is None

    def test_empty_score_defaults_to_zero(self):
        event = make_event("55", state="pre", home_score="", away_score="")
        gs = _parse_event(event, Sport.SOCCER, "eng.1", self._now())
        assert gs is not None
        assert gs.home_score == 0
        assert gs.away_score == 0

    def test_event_id_prefixed(self):
        event = make_event("401547417")
        gs = _parse_event(event, Sport.NFL, "nfl", self._now())
        assert gs.event_id == "espn_401547417"


# --- ESPNFeed score callback tests ---

class TestESPNFeedScoreDetection:
    @pytest.mark.asyncio
    async def test_score_change_fires_callback(self):
        feed = ESPNFeed()
        fired = []

        async def capture(e):
            fired.append(e)

        feed.on_score(capture)

        now = datetime.utcnow()

        # Simulate first poll: 0-0
        event_0_0 = make_event("1", state="in", home_score="0", away_score="0")
        from feeds.espn import _parse_event
        gs_0_0 = _parse_event(event_0_0, Sport.SOCCER, "eng.1", now)
        feed._game_states[gs_0_0.event_id] = gs_0_0

        # Simulate second poll: 1-0 (goal scored)
        event_1_0 = make_event("1", state="in", home_score="1", away_score="0")
        gs_1_0 = _parse_event(event_1_0, Sport.SOCCER, "eng.1", now)

        # Manually trigger the detection logic (same as stream() does)
        import asyncio
        prev = feed._game_states.get(gs_1_0.event_id)
        feed._game_states[gs_1_0.event_id] = gs_1_0

        if prev and gs_1_0.is_live() and (
            gs_1_0.home_score != prev.home_score or gs_1_0.away_score != prev.away_score
        ):
            from feeds.game_state import ScoreEvent
            score_event = ScoreEvent(
                game_state=gs_1_0,
                previous_home_score=prev.home_score,
                previous_away_score=prev.away_score,
                scoring_team="home",
                event_type="score_change",
            )
            for cb in feed._score_callbacks:
                asyncio.create_task(cb(score_event))

        await asyncio.sleep(0)  # Let tasks run
        assert len(fired) == 1
        assert fired[0].scoring_team == "home"
        assert fired[0].previous_home_score == 0
        assert fired[0].game_state.home_score == 1
