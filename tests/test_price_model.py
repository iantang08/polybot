import pytest
from feeds.game_state import GameState, Sport, GameStatus
from market.price_model import estimate_win_prob


def make_game(sport, home_score, away_score, clock, period=1, status=GameStatus.IN_PROGRESS):
    return GameState(
        event_id="test-001",
        sport=sport,
        home_team="Home FC",
        away_team="Away FC",
        home_score=home_score,
        away_score=away_score,
        clock=clock,
        period=period,
        status=status,
    )


class TestSoccerPriceModel:
    def test_level_game_early_favors_home(self):
        gs = make_game(Sport.SOCCER, 0, 0, "10:00")
        prob = estimate_win_prob(gs)
        assert prob is not None
        assert 0.4 < prob < 0.6  # Close to even with slight home advantage

    def test_home_team_leading_late_high_prob(self):
        gs = make_game(Sport.SOCCER, 1, 0, "85:00")
        prob = estimate_win_prob(gs)
        assert prob is not None
        assert prob > 0.90  # Very likely home wins

    def test_home_team_losing_late_low_prob(self):
        gs = make_game(Sport.SOCCER, 0, 1, "85:00")
        prob = estimate_win_prob(gs)
        assert prob is not None
        assert prob < 0.10

    def test_finished_game_returns_none(self):
        gs = make_game(Sport.SOCCER, 2, 1, "90:00", status=GameStatus.FINISHED)
        prob = estimate_win_prob(gs)
        assert prob is None


class TestNBAPriceModel:
    def test_level_game_returns_near_half(self):
        gs = make_game(Sport.NBA, 50, 50, "Q3 6:00", period=3)
        prob = estimate_win_prob(gs)
        assert prob is not None
        assert 0.4 < prob < 0.6

    def test_large_lead_high_prob(self):
        gs = make_game(Sport.NBA, 90, 70, "Q4 2:00", period=4)
        prob = estimate_win_prob(gs)
        assert prob is not None
        assert prob > 0.85
