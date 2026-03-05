"""
Converts real-world GameState into a win probability estimate.

Phase 1: lookup tables based on score differential and time remaining.
These are calibrated from historical data; replace with ML model as data accumulates.

Key insight: after a goal/score, the real probability shifts immediately.
The market takes 15-40s to catch up. This is our window.
"""

import logging
from feeds.game_state import GameState, Sport

logger = logging.getLogger(__name__)


def estimate_win_prob(game_state: GameState) -> float | None:
    """
    Returns probability (0-1) that home team wins.
    Returns None if game is not live or sport not supported.
    """
    if not game_state.is_live():
        return None

    estimator = _ESTIMATORS.get(game_state.sport)
    if estimator is None:
        logger.debug("No price model for sport: %s", game_state.sport)
        return None

    return estimator(game_state)


def _soccer_win_prob(gs: GameState) -> float:
    """
    Soccer win probability by score diff and time elapsed.
    Source: calibrated against historical EPL/UCL data (Dixon-Coles model approximation).
    """
    diff = gs.score_diff()
    minutes = _parse_soccer_minutes(gs.clock)
    time_remaining = max(0, 90 - minutes) / 90  # fraction of match remaining

    # Base probability from score differential
    # At 0-0 with full time remaining ≈ 45% home win (home advantage)
    base = {
        -3: 0.02, -2: 0.06, -1: 0.18,
         0: 0.45,
         1: 0.80,  2: 0.93,  3: 0.98,
    }
    clamped_diff = max(-3, min(3, diff))
    prob_at_full_time = base[clamped_diff]

    # Blend toward final result as time runs out
    # When time_remaining=0 → outcome is certain (diff determines winner)
    if diff > 0:
        certain_prob = 1.0
    elif diff < 0:
        certain_prob = 0.0
    else:
        certain_prob = 0.45  # draw territory

    return certain_prob + time_remaining * (prob_at_full_time - certain_prob)


def _nba_win_prob(gs: GameState) -> float:
    """NBA win probability by score differential and time remaining."""
    diff = gs.score_diff()
    quarters_remaining = max(0, 4 - gs.period)
    clock_parts = gs.clock.replace("Q", "").split()
    minutes_in_quarter = _parse_mm_ss(clock_parts[-1] if clock_parts else "12:00") / 60
    total_minutes_remaining = quarters_remaining * 12 + minutes_in_quarter
    fraction_remaining = total_minutes_remaining / 48  # NBA = 48 min

    # NBA: each point ~1.5% swing at midgame
    raw = 0.5 + diff * 0.015
    raw = max(0.02, min(0.98, raw))

    # As time runs out, converge to certainty
    if diff > 0:
        certain = 1.0
    elif diff < 0:
        certain = 0.0
    else:
        certain = 0.5

    return certain + fraction_remaining * (raw - certain)


def _nfl_win_prob(gs: GameState) -> float:
    """NFL win probability by score differential and quarter."""
    diff = gs.score_diff()
    quarters_remaining = max(0, 4 - gs.period)
    fraction_remaining = quarters_remaining / 4

    # NFL: larger score swings matter less early, more late
    raw = 0.5 + diff * 0.025
    raw = max(0.02, min(0.98, raw))

    if diff > 0:
        certain = 1.0
    elif diff < 0:
        certain = 0.0
    else:
        certain = 0.5

    return certain + fraction_remaining * (raw - certain)


def _parse_soccer_minutes(clock: str) -> int:
    """Parse soccer clock string like '72:34' or '45+2' → integer minutes."""
    try:
        base = clock.split("+")[0].split(":")[0]
        return int(base)
    except (ValueError, IndexError):
        return 45  # default to halftime


def _parse_mm_ss(clock: str) -> float:
    """Parse 'MM:SS' → total seconds."""
    try:
        parts = clock.split(":")
        return int(parts[0]) * 60 + int(parts[1])
    except (ValueError, IndexError):
        return 720  # default 12 minutes


_ESTIMATORS = {
    Sport.SOCCER: _soccer_win_prob,
    Sport.NBA: _nba_win_prob,
    Sport.NFL: _nfl_win_prob,
}
