"""
Latency tracking at each pipeline step.
Prints rolling stats and stores recent measurements.
"""

import logging
from collections import deque
from datetime import datetime
from statistics import mean, median

logger = logging.getLogger(__name__)

_measurements: dict[str, deque] = {}
_MAX_SAMPLES = 1000


def record_latency(name: str, start: datetime, end: datetime | None = None) -> float:
    """Record a latency measurement in milliseconds."""
    if end is None:
        end = datetime.utcnow()
    ms = (end - start).total_seconds() * 1000

    if name not in _measurements:
        _measurements[name] = deque(maxlen=_MAX_SAMPLES)
    _measurements[name].append(ms)

    logger.debug("LATENCY %s=%.1fms", name, ms)
    return ms


def get_stats(name: str) -> dict:
    samples = list(_measurements.get(name, []))
    if not samples:
        return {}
    return {
        "count": len(samples),
        "mean_ms": round(mean(samples), 1),
        "median_ms": round(median(samples), 1),
        "min_ms": round(min(samples), 1),
        "max_ms": round(max(samples), 1),
        "p95_ms": round(sorted(samples)[int(len(samples) * 0.95)], 1),
    }


def all_stats() -> dict:
    return {name: get_stats(name) for name in _measurements}
