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
