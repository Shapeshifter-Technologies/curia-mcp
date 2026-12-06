"""The CRAP formula and the strict gate (AGENTS.md, "CRAP measurement")."""

from __future__ import annotations

import math

THRESHOLD = 30.0


class MeasurementError(Exception):
    """An invalid or incomplete measurement: it can never pass the gate."""


def crap(complexity: int, coverage: float) -> float:
    """CRAP = C² × (1 − v)³ + C, unrounded. Refuses C < 1 and v outside [0, 1]."""
    if isinstance(complexity, bool) or not isinstance(complexity, int) or complexity < 1:
        raise MeasurementError(f"complexity must be an integer >= 1, got {complexity!r}")
    if not isinstance(coverage, (int, float)) or not math.isfinite(coverage) or not 0.0 <= coverage <= 1.0:
        raise MeasurementError(f"coverage must be a finite fraction in [0, 1], got {coverage!r}")
    return complexity**2 * (1.0 - coverage) ** 3 + complexity


def fails_gate(score: float) -> bool:
    """Every eligible function must score strictly below 30; exactly 30 fails."""
    return score >= THRESHOLD
