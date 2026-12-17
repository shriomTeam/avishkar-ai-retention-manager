"""Retention rules. Pure functions: no database, no clock. Easy to test and to explain.

Segments
- dormant: no visit for longer than max(dormant_days, 1.5 x the patient's usual gap) and nothing booked.
- at_risk: still active, but the score reaches the "watch" level.
- active / new: everything else.

Score (0 to 100), each part is shown to staff as a signal:
- overdue:      up to 50 points when days since last visit are 0.8x to 1.5x the usual gap.
- missed:       10 points per missed appointment in a row (max 30).
- spend drop:   15 points if spend in the last 6 months fell below 60% of the 6 months before, 20 if below 30%.
- one visit:    30 to 60 points for a patient with one visit and no rebooking after 21 days.
- package:      10 points if a package with sessions left expires within 30 days.
"""

import math
from bisect import bisect_left
from dataclasses import dataclass, field
from decimal import Decimal

from app.modules.patients import Features


@dataclass(frozen=True)
class Thresholds:
    dormant_days: int = 60
    critical: int = 80
    high: int = 60
    watch: int = 40
    package_days: int = 14  # a package this close to expiry triggers its own action
    review_enabled: bool = False  # the clinic has set a review link


@dataclass
class Assessment:
    segment: str
    score: int = 0
    level: str | None = None
    signals: list[str] = field(default_factory=list)
    predicted_lapse_days: int | None = None


def _clamp(x: float, lo: float = 0.0, hi: float = 1.0) -> float:
    return max(lo, min(hi, x))


def assess(f: Features, th: Thresholds) -> Assessment:
    days = f.days_since_last_visit
    if f.visit_count == 0 or days is None:
        return Assessment("new")

    dormant_after = max(th.dormant_days, int(1.5 * f.cadence_days) if f.cadence_days else 0)
    if days >= dormant_after and not f.has_future_appt:
        return Assessment("dormant", signals=[f"{days} days since last visit"])

    score, signals = 0, []
    if f.visit_count == 1:
        if days > 21:
            score += int(30 + 30 * _clamp((days - 21) / 39))
            signals.append("Single visit and no rebooking (most new patients never return)")
    elif f.cadence_days:
        ratio = days / f.cadence_days
        points = int(50 * _clamp((ratio - 0.8) / 0.7))
        if points:
            score += points
            signals.append(f"{days} days since last visit, usual gap is {f.cadence_days}")

    if f.consecutive_misses:
        score += 10 * min(f.consecutive_misses, 3)
        signals.append(f"{f.consecutive_misses} missed or cancelled appointment{'s' if f.consecutive_misses > 1 else ''} in a row")

    if f.spend_prior_180 > 0:
        ratio_spend = f.spend_recent_180 / f.spend_prior_180
        if ratio_spend < Decimal("0.3"):
            score += 20
        elif ratio_spend < Decimal("0.6"):
            score += 15
        if ratio_spend < Decimal("0.6"):
            signals.append(f"Spend down {round(100 * (1 - ratio_spend))}% vs the 6 months before")

    if f.expiring_package_days is not None and f.expiring_package_days <= 30:
        score += 10
        signals.append(f"{f.expiring_package_sessions} session(s) left on a package that expires in {f.expiring_package_days} days")

    if f.has_future_appt:  # a booked visit lowers the risk
        score = int(score * 0.5)

    score = min(score, 100)
    level = "critical" if score >= th.critical else "high" if score >= th.high else "watch" if score >= th.watch else None
    if level is None:
        return Assessment("active", score=score, signals=signals)
    return Assessment("at_risk", score, level, signals, max(dormant_after - days, 0))


# ---------- Today priority: Value + Timing + Urgency (0 to 100) ----------
#
# Only dormant patients reach the list: days since the last visit must be at least the clinic's
# "Dormant after (days)" setting. Someone who came in more recently never appears, whatever they score.
# One number then decides who staff should contact today.
#   Value   (max 35): 35 x the patient's percentile rank by total spend in the clinic.
#   Timing  (max 35): from days overdue = days since last visit minus the usual gap.
#                     0 or less: 0 | 1 to 90: rises 0 to 35 | 90 to 180: 35 | 180 to 365: falls 35 to 10 | over 365: 10
#   Urgency (max 30): the highest one only. Package ends within 7 days: 30 | in 8 to 14 days: 20 | missed last visit: 15

VALUE_MAX = 35
TIMING_MAX = 35
DEFAULT_GAP_DAYS = 60  # usual gap when there is only one visit


def spend_percentiles(spends: dict) -> dict:
    """Percentile rank (0 to 1) of each patient's total spend within the clinic.
    Share of patients who spent strictly less, divided by (patients - 1). Equal spend gives equal rank, zero spend gives 0.
    A clinic with one patient has nobody to compare with: that patient is the top spender if they spent anything."""
    n = len(spends)
    if n == 0:
        return {}
    ordered = sorted(spends.values())
    out = {}
    for pid, v in spends.items():
        if v <= 0:
            out[pid] = 0.0
        elif n == 1:
            out[pid] = 1.0
        else:
            below = bisect_left(ordered, v)
            out[pid] = below / (n - 1)
    return out


def timing_points(days_overdue: int) -> float:
    d = days_overdue
    if d <= 0:
        return 0.0
    if d <= 90:
        return TIMING_MAX * d / 90
    if d <= 180:
        return float(TIMING_MAX)
    if d <= 365:
        return TIMING_MAX - 25 * (d - 180) / 185
    return 10.0


def urgency_points(package_days: int | None, missed_last: bool) -> tuple[int, str | None]:
    """(points, why). Highest one only. A package that already ended (package_days is None) gives nothing."""
    if package_days is not None and package_days <= 7:
        return 30, "package"
    if package_days is not None and package_days <= 14:
        return 20, "package"
    if missed_last:
        return 15, "missed"
    return 0, None


@dataclass
class Priority:
    score: int
    value: float
    timing: float
    urgency: int
    reason: str
    days_overdue: int


def _half_up(x: float) -> int:
    return int(math.floor(x + 0.5))


def priority(f: Features, percentile: float, dormant_days: int = 0) -> Priority | None:
    """The Today score for one patient, or None when they should not be on the list at all:
    never visited, a visit already booked, visited too recently to count as dormant, or nothing
    to act on (no Timing and no Urgency).

    dormant_days is the clinic's "Dormant after (days)" setting: a patient who visited more
    recently than that is not on the Today list at all."""
    if f.visit_count == 0 or f.days_since_last_visit is None or f.has_future_appt:
        return None
    if f.days_since_last_visit < dormant_days:
        return None
    gap = f.cadence_days if (f.visit_count > 1 and f.cadence_days) else DEFAULT_GAP_DAYS
    overdue = f.days_since_last_visit - gap
    timing = timing_points(overdue)
    urgency, why = urgency_points(f.expiring_package_days, f.consecutive_misses > 0)
    if timing == 0 and urgency == 0:
        return None
    value = VALUE_MAX * (percentile if f.ltv > 0 else 0.0)
    parts = []
    if percentile >= 0.9 and f.ltv > 0:
        parts.append("Top spender")
    elif percentile >= 0.7 and f.ltv > 0:
        parts.append("High spender")
    if timing > 0:
        parts.append(f"{overdue} days overdue")
    if why == "package":
        d = f.expiring_package_days
        parts.append("Package ends today" if d == 0 else f"Package ends in {d} day{'s' if d != 1 else ''}")
    elif why == "missed":
        parts.append("Missed last appointment")
    return Priority(_half_up(value + timing + urgency), value, timing, urgency, ", ".join(parts), overdue)
