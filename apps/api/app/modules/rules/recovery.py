"""Estimated recovery value of the Dormant list: what dormant patients are likely to spend in the next 90 days.

    estimate = sum over dormant patients of  P(return in 90 days) x value in 90 days if they return

P starts from the clinic's own reactivation rate R (smoothed toward the industry default R0 while the clinic has little
history) and is shared out by a weight for how overdue and how loyal each patient is, so that the expected number of
returning patients stays R x the dormant count. The range comes from the uncertainty in R alone (a Beta posterior).

Pure arithmetic on numbers our own code reads from the clinic's data. No AI call, nothing leaves the app.
"""

import math
from dataclasses import dataclass

HORIZON_DAYS = 90
P_CAP = 0.9  # no patient is ever "certain" to come back
PRIOR_WEIGHT = 50  # k: after this many contacted patients the clinic's own rate and the default count equally
RANGE = (0.05, 0.95)  # the low and high edge of the shown range


@dataclass(frozen=True)
class IndustryDefaults:
    r0: float  # starting reactivation rate, until the clinic has its own history
    cadence_days: int  # usual gap between visits, for a patient with fewer than 2 visits
    decay: float  # lambda: how fast the chance falls as a patient gets more overdue
    visit_cap: int  # the most visits counted in 90 days
    one_off: tuple[str, ...]  # words in a service name that mark a one-off procedure, left out of the typical visit


# Starting assumptions, not published benchmarks: check them against real clinics. A clinic's own data replaces r0.
INDUSTRIES: dict[str, IndustryDefaults] = {
    "medspa": IndustryDefaults(r0=0.15, cadence_days=120, decay=0.5, visit_cap=2, one_off=()),
    "aesthetic": IndustryDefaults(
        r0=0.10, cadence_days=180, decay=0.3, visit_cap=1,
        one_off=("surgery", "surgical", "lift", "augmentation", "rhinoplasty", "blepharoplasty", "liposuction",
                 "abdominoplasty", "tummy tuck", "implant", "reduction", "chirurgie", "lifting", "rhinoplastie",
                 "blépharoplastie", "liposuccion", "abdominoplastie")),
}
DEFAULT_INDUSTRY = "medspa"  # dental is not enabled yet: it falls back here until we have dental clinic data


def industry_defaults(industry: str | None) -> IndustryDefaults:
    return INDUSTRIES.get((industry or "").lower(), INDUSTRIES[DEFAULT_INDUSTRY])


@dataclass(frozen=True)
class DormantPatient:
    days_away: int  # days since the last completed visit
    cadence_days: int | None  # median gap between the patient's visits, None with fewer than 2 visits
    visits: int  # completed visits
    typical_visit: float | None  # median price of the patient's repeatable visits, None when there are none


@dataclass(frozen=True)
class Estimate:
    value: float
    low: float
    high: float
    rate: float  # R, the clinic's smoothed reactivation rate
    contacted: int
    recovered: int
    returners: float = 0.0  # expected number of dormant patients who come back in 90 days


def clinic_rate(contacted: int, recovered: int, r0: float, k: int = PRIOR_WEIGHT) -> tuple[float, float]:
    """Beta posterior of the reactivation rate: (alpha, beta). Its mean is (recovered + k*r0) / (contacted + k)."""
    recovered = max(0, min(recovered, contacted))
    return recovered + k * r0, (contacted - recovered) + k * (1 - r0)


def recency(days_away: int, cadence: int, decay: float) -> float:
    overdue = days_away / max(cadence, 1)
    return 1 / (1 + decay * max(0.0, overdue - 1))


def loyalty(visits: int) -> float:
    return min(1.5, 0.8 + 0.1 * visits)


def share_out(rate: float, weights: list[float], cap: float = P_CAP) -> list[float]:
    """Each patient's chance, proportional to their weight, summing to rate x count and never above the cap.

    A chance that would pass the cap is held at the cap and the rest is shared again among the others, until nothing
    is left over. When every patient is at the cap the total stops at cap x count.
    """
    n = len(weights)
    target = min(rate, cap) * n
    p = [0.0] * n
    free = [i for i, w in enumerate(weights) if w > 0]
    if not free:  # no one has any weight: everyone gets the clinic rate
        return [min(rate, cap)] * n
    left = target
    while free and left > 1e-12:
        total_w = sum(weights[i] for i in free)
        over = [i for i in free if left * weights[i] / total_w >= cap]
        if not over:
            for i in free:
                p[i] = left * weights[i] / total_w
            break
        for i in over:
            p[i] = cap
        left -= cap * len(over)
        free = [i for i in free if i not in over]
    return p


def visits_in_horizon(cadence: int, visit_cap: int) -> float:
    """Expected visits in 90 days for a patient who comes back: at least the one visit that brings them back."""
    return min(float(visit_cap), max(1.0, HORIZON_DAYS / max(cadence, 1)))


def _sum(patients: list[DormantPatient], probs: list[float], cfg: IndustryDefaults, fallback_visit: float) -> float:
    total = 0.0
    for pt, pr in zip(patients, probs, strict=True):
        visit = pt.typical_visit if pt.typical_visit is not None else fallback_visit
        total += pr * visit * visits_in_horizon(pt.cadence_days or cfg.cadence_days, cfg.visit_cap)
    return total


def estimate(patients: list[DormantPatient], contacted: int, recovered: int, cfg: IndustryDefaults,
             clinic_typical_visit: float | None, r0: float | None = None) -> Estimate:
    """The 90-day recovery estimate with its range. `clinic_typical_visit` is the clinic's median repeatable visit,
    used for a patient with no repeatable visit of their own (never their lifetime value, which can hold a surgery).
    `r0` overrides the industry's starting rate (the clinic's own `reactivation_rate` setting)."""
    a, b = clinic_rate(contacted, recovered, cfg.r0 if r0 is None else r0)
    rate = a / (a + b)
    if not patients:
        return Estimate(0.0, 0.0, 0.0, rate, contacted, recovered, 0.0)
    weights = [recency(pt.days_away, pt.cadence_days or cfg.cadence_days, cfg.decay) * loyalty(pt.visits)
               for pt in patients]
    fallback = clinic_typical_visit or 0.0

    def at(r: float) -> float:
        return _sum(patients, share_out(r, weights), cfg, fallback)

    low_r, high_r = beta_quantile(RANGE[0], a, b), beta_quantile(RANGE[1], a, b)
    return Estimate(at(rate), at(low_r), at(high_r), rate, contacted, recovered, sum(share_out(rate, weights)))


LEGACY_RATE = 0.15


def legacy_estimate(avg_visits: list[float], rate: float = LEGACY_RATE) -> Estimate:
    """The first estimate, kept while both run side by side: rate x the sum of each dormant patient's LTV / visits.
    `avg_visits` holds that LTV / visits per patient."""
    value = rate * sum(avg_visits)
    return Estimate(value, value, value, rate, 0, 0, rate * len(avg_visits))


# Beta percentiles without scipy: the regularized incomplete beta by continued fraction, then bisection.

def _betacf(a: float, b: float, x: float) -> float:
    tiny = 1e-300
    qab, qap, qam = a + b, a + 1, a - 1
    c, d = 1.0, 1 - qab * x / qap
    d = 1 / (d if abs(d) > tiny else tiny)
    h = d
    for m in range(1, 300):
        m2 = 2 * m
        aa = m * (b - m) * x / ((qam + m2) * (a + m2))
        d = 1 + aa * d
        d = 1 / (d if abs(d) > tiny else tiny)
        c = 1 + aa / c
        c = c if abs(c) > tiny else tiny
        h *= d * c
        aa = -(a + m) * (qab + m) * x / ((a + m2) * (qap + m2))
        d = 1 + aa * d
        d = 1 / (d if abs(d) > tiny else tiny)
        c = 1 + aa / c
        c = c if abs(c) > tiny else tiny
        delta = d * c
        h *= delta
        if abs(delta - 1) < 1e-12:
            break
    return h


def beta_cdf(x: float, a: float, b: float) -> float:
    if x <= 0:
        return 0.0
    if x >= 1:
        return 1.0
    front = math.exp(math.lgamma(a + b) - math.lgamma(a) - math.lgamma(b) + a * math.log(x) + b * math.log(1 - x))
    if x < (a + 1) / (a + b + 2):
        return front * _betacf(a, b, x) / a
    return 1 - front * _betacf(b, a, 1 - x) / b


def beta_quantile(q: float, a: float, b: float) -> float:
    lo, hi = 0.0, 1.0
    for _ in range(100):
        mid = (lo + hi) / 2
        if beta_cdf(mid, a, b) < q:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2
