"""Which category a patient falls in, and the segments (sets of criteria) they match, from the most specific to everyone.

Everything here runs in our own code. A clinic's service name is free text and may name a medicine, so it is turned into
one of a fixed list of treatments. Criteria may also name a service, a service category or a practitioner of the clinic: a
key holds only an id for those (see own_id), and the AI is told the fixed treatment instead.
"""

import hashlib
import re
from collections import Counter
from dataclasses import dataclass
from datetime import datetime
from functools import lru_cache
from typing import get_args
from zoneinfo import ZoneInfo

from app.core.message_rules import plain
from app.modules.ai_agent import Treatment


@dataclass(frozen=True)
class Info:
    category: str
    en: str  # fills {treatment_name}: "your {treatment_name}"
    fr: str  # "votre {treatment_name}"
    words: tuple[str, ...]
    sensitive: bool = False  # never named, neither to the AI nor in the message
    outreach: bool = True  # may we write to a patient about it at all?


NEUTRAL = {"en": "treatment", "fr": "soin"}  # what a sensitive or unknown treatment is called in a message

# The first match wins, so sensitive treatments come first. Short words (4 letters or fewer) must be whole words.
TREATMENTS: dict[str, Info] = {
    "weight_loss": Info("medical", "treatment", "soin", (
        "semaglutide", "tirzepatide", "ozempic", "wegovy", "mounjaro", "glp1", "weightloss", "pertedepoids"), True, False),
    "antiwrinkle": Info("injectables", "treatment", "soin", (
        "botox", "botuli", "neurotox", "toxine", "dysport", "azzalure", "bocouture", "xeomin", "vistabel", "jeuveau", "daxxify",
        "antiwrinkle", "antiride"), True),
    "skin_booster": Info("injectables", "treatment", "soin", ("skinbooster", "profhilo", "redensity", "prp", "sculptra", "radiesse"), True),
    "filler": Info("injectables", "treatment", "soin", (
        "filler", "hyaluroni", "comblement", "injection", "juvederm", "restylane", "rhinomodelage", "lipaugment",
        "augmentationdeslevres"), True),
    "iv_therapy": Info("medical", "treatment", "soin", ("perfusion", "ivtherapy", "ivdrip", "iv", "nad"), True),
    "laser_hair_removal": Info("laser", "laser hair removal", "épilation laser", (
        "epilationlaser", "laserhair", "hairremoval", "lhr", "epilationdefinitive", "epilationlumiere")),
    "waxing": Info("beauty", "waxing appointment", "épilation", ("epilation", "waxing", "cire", "wax")),
    "scalp_care": Info("hair", "scalp treatment", "soin du cuir chevelu", ("cuirchevelu", "scalp", "capillaire", "soindescheveux", "headspa")),
    "lymphatic_massage": Info("body", "lymphatic massage", "massage drainant", ("drainage", "lymphatique", "lymphatic", "renatafranca", "pressotherapie")),
    "skin_renewal": Info("skin", "skin renewal treatment", "soin de la peau", (
        "microneedling", "nanoneedling", "dermapen", "mesotherap", "biomeso", "pdrn", "polynucleotide", "prx")),
    "peel": Info("skin", "peel", "peeling", ("peel", "peeling")),
    "facial": Info("skin", "facial", "soin du visage", (
        "hydrafacial", "hydraface", "facial", "soinduvisage", "soinvisage", "visage", "coreen", "korean", "glassskin",
        "microdermabrasion", "nettoyagedepeau", "antitache")),
    "body_contouring": Info("body", "body treatment", "soin du corps", (
        "minceur", "contouring", "indiba", "radiofrequen", "cryo", "cellulite", "emsculpt", "lipocavitation", "palper", "ventre",
        "fesses", "cuisses", "soincorps", "soinducorps")),
    "light_therapy": Info("laser", "light treatment", "soin par la lumière", ("ipl", "photorajeunissement", "luminotherapie", "laser", "led")),
    "lashes": Info("beauty", "lash appointment", "rendez-vous cils", ("cils", "lash", "lashes", "lashlift", "lashext")),
    "brows": Info("beauty", "brow appointment", "rendez-vous sourcils", ("sourcil", "brow", "brows", "microblading")),
    "nails": Info("beauty", "nail appointment", "rendez-vous ongles", ("manucure", "manicure", "pedicure", "ongles", "nail", "nails", "vernis")),
    "haircare": Info("hair", "hair appointment", "rendez-vous coiffure", (
        "coloration", "balayage", "meches", "coupe", "brushing", "haircut", "coiffure", "haircolo")),
    "massage": Info("wellness", "massage", "massage", ("massage", "modelage", "relaxant", "detente")),
    "consultation": Info("other", "consultation", "consultation", ("consultation", "bilan", "diagnostic")),
    "other": Info("other", "treatment", "soin", (), True),  # a name we do not know could hold anything
}
assert set(TREATMENTS) == set(get_args(Treatment)), "the catalog and the prompt allowlist must list the same treatments"

_ADDON = re.compile(r"\s*(option|add-?on|supplement|ajout|extra|upgrade)\b")


def treatment_code(service: str | None, category: str | None = None) -> str | None:
    """The fixed treatment behind a service name. None for an empty name or an add-on to another treatment."""
    if not (service or "").strip() or _ADDON.match(plain(service)):
        return None
    # Sensitive words count wherever they are written: "Forfait visage" in the category "Botox" is not a facial.
    both = f"{service} {category or ''}"
    for text, only_sensitive in ((both, True), (service, False), (both, False)):
        joined = re.sub(r"[^a-z0-9]", "", plain(text))
        words = set(re.findall(r"[a-z0-9]+", plain(text)))
        for code, info in TREATMENTS.items():
            if only_sensitive and not info.sensitive:
                continue
            if any((w in words) if len(w) <= 4 else (w in joined) for w in info.words):
                return code
    return "other"


WINDOWS = ((91, "0-3m"), (183, "3-6m"), (274, "6-9m"), (365, "9-12m"))


def lapse_window(days: int | None) -> str | None:
    if days is None or days < 0:
        return None
    return next((name for limit, name in WINDOWS if days < limit), "12m+")


def visit_tier(visits: int) -> str | None:
    return None if visits < 1 else "t1" if visits == 1 else "t2" if visits <= 4 else "t3"


def own_id(name: str | None) -> str | None:
    """A short id for a name from the clinic's own records (a service, a service category, a practitioner). The same name
    always has the same id, so criteria survive the next import, and the name itself never goes into a segment key."""
    text = " ".join((name or "").casefold().split())
    return hashlib.sha256(text.encode()).hexdigest()[:10] if text else None


@dataclass(frozen=True)
class Traits:
    treatment: str | None = None
    window: str | None = None
    tier: str | None = None
    injector: bool = False
    service: str | None = None  # own_id of the clinic's own service, its own category for it, and who did the visit
    group: str | None = None
    staff: str | None = None
    gender: str | None = None
    spend: int = 0
    missed: bool = False  # did not come to the last appointment
    when: str | None = None

    @property
    def category(self) -> str | None:
        return TREATMENTS[self.treatment].category if self.treatment else None


def traits(treatment: str | None, last_visit_at: datetime | None, visits: int, injector: bool, now: datetime, **more) -> Traits:
    days = (now - last_visit_at).days if last_visit_at else None
    return Traits(treatment, lapse_window(days), visit_tier(visits), injector, **more)


def usual_time(starts: list[datetime], tz: ZoneInfo) -> str | None:
    """When the patient mostly comes, in the clinic's own time. None when no kind of day has more than half the visits."""
    def kind(at: datetime) -> str:
        local = at.astimezone(tz)
        return "weekend" if local.weekday() >= 5 else "evening" if local.hour >= 17 else "weekday"

    if not starts:
        return None
    name, n = Counter(kind(x) for x in starts).most_common(1)[0]
    return name if n * 2 > len(starts) else None


UNIVERSAL, ANY = "universal", "any"
CATEGORIES = tuple(dict.fromkeys(i.category for i in TREATMENTS.values()))
WINDOW_NAMES, TIERS = (*(w for _, w in WINDOWS), "12m+"), ("t1", "t2", "t3")
GENDERS, TIMES = ("f", "m"), ("weekday", "evening", "weekend")
MAX_SPEND = 1_000_000
_OWN = re.compile(r"[0-9a-f]{10}")


def segment(treatment: str | None = None, category: str | None = None, window: str | None = None, tier: str | None = None,
            injector: bool = False, *, service: str | None = None, group: str | None = None, staff: str | None = None,
            gender: str | None = None, spend: int | None = None, missed: bool = False, when: str | None = None) -> tuple[int, str]:
    """(level, key) of a set of criteria. What is left out means "any". One set of criteria has exactly one key.

    Level: 1 a treatment with the injector, 2 a treatment, 3 a category and something more, 4 one wide condition, 5 everyone.
    A service of the clinic counts as a treatment and its own service category as a category."""
    injector = injector and not staff  # a named practitioner is always on record
    extras = [f"{k}={v}" for k, v in (("staff", staff), ("gender", gender), ("spend", spend), ("missed", "yes" if missed else None),
                                      ("when", when)) if v]
    more = bool(window or tier or injector or extras)
    if treatment or service:
        level = 1 if injector or staff else 2
    elif category or group:
        level = 3 if more else 4
    else:
        level = 4 if more else 5
    if level == 5:
        return 5, UNIVERSAL
    if category and not (treatment or service or group or tier or injector or extras):
        return level, f"{category}|{window}" if window else category
    # "other" is both a treatment and a category, so a category is marked here
    who = f"s:{service}" if service else f"g:{group}" if group else treatment or (f"c:{category}" if category else ANY)
    return level, "|".join([who, window or ANY, tier or ANY, *(["injector"] if injector else []), *extras])


@lru_cache(maxsize=4096)
def _parse(level: int, key: str) -> dict:
    parts, f = key.split("|"), {}
    while len(parts) > 3 and "=" in parts[-1]:
        name, value = parts.pop().split("=", 1)
        f[name] = value
    if len(parts) == 4 and parts[3] == "injector":
        f["injector"] = True
        parts.pop()
    if len(parts) in (1, 2) and key != UNIVERSAL:
        f["category"] = parts[0]
    elif len(parts) == 3 and parts[0] != ANY:
        kind = {"c": "category", "s": "service", "g": "group"}.get(parts[0][:1]) if parts[0][1:2] == ":" else None
        f[kind or "treatment"] = parts[0][2:] if kind else parts[0]
    if len(parts) > 1 and parts[1] != ANY:
        f["window"] = parts[1]
    if len(parts) > 2 and parts[2] != ANY:
        f["tier"] = parts[2]
    if "spend" in f:
        f["spend"] = int(f["spend"])  # not a number: a ValueError too
    if "missed" in f:
        f["missed"] = f["missed"] == "yes"
    allowed = {"treatment": TREATMENTS, "category": CATEGORIES, "window": WINDOW_NAMES, "tier": TIERS, "gender": GENDERS, "when": TIMES,
               "spend": range(1, MAX_SPEND + 1)}
    known = {*allowed, "injector", "service", "group", "staff", "missed"}
    if not set(f) <= known or any(f[k] not in v for k, v in allowed.items() if k in f) \
            or any(not _OWN.fullmatch(f[k]) for k in ("service", "group", "staff") if k in f) or segment(**f) != (level, key):
        raise ValueError("Unknown segment")
    return f


def parse_key(level: int, key: str) -> dict:
    """A segment key back into its fixed fields. Raises ValueError for anything that is not a real segment."""
    names = {"window": "lapse_window", "tier": "visit_tier", "injector": "injector_on_record"}
    out = {names.get(k, k): v for k, v in _parse(level, key).items()}
    if out.get("treatment"):
        out["category"] = TREATMENTS[out["treatment"]].category
    return out


def fits(t: Traits, level: int, key: str) -> bool:
    """Does this patient meet every condition of the segment?"""
    return all(t.spend >= v if k == "spend" else getattr(t, k) == v for k, v in _parse(level, key).items())


def rank(level: int, key: str) -> tuple:
    """Higher wins when a patient meets several segments. What the visit was for counts most: the clinic's own service, its own
    category, then our treatment and our category. Then the conditions, in this order. For one patient no two are equal."""
    f = _parse(level, key)
    who = next((n for n, k in ((4, "service"), (3, "group"), (2, "treatment"), (1, "category")) if k in f), 0)
    return (who, "window" in f, "missed" in f, "staff" in f, f.get("spend", 0), "tier" in f, "injector" in f, "gender" in f, "when" in f)


def ladder(t: Traits) -> list[tuple[int, str]]:
    """The segments worth proposing for a patient like this one: the exact one and the wider ones around it."""
    out: list[tuple[int, str]] = []
    if t.treatment and t.window and t.tier:
        if t.injector:
            out.append(segment(t.treatment, None, t.window, t.tier, True))
        out.append(segment(t.treatment, None, t.window, t.tier))
    if t.service:
        out.append(segment(service=t.service))
    if t.group:
        out.append(segment(group=t.group))
    if t.category and t.window:
        out.append(segment(None, t.category, t.window))
    if t.category:
        out.append(segment(None, t.category))
    return [*out, segment()]


def treatment_name(code: str | None, lang: str) -> str:
    info = TREATMENTS.get(code or "")
    if info is None or info.sensitive:
        return NEUTRAL[lang]
    return info.fr if lang == "fr" else info.en


def service_name(name: str | None, code: str | None) -> str | None:
    """The clinic's own name for a service, fit for a message: no "(20min)" and no loose dashes. None when the treatment is
    sensitive or unknown, so the message is not used for that patient."""
    if code is None or TREATMENTS[code].sensitive:
        return None
    text = re.sub(r"\([^)]*\)", " ", name or "")
    text = " ".join(re.sub(r"(\s+-)+\s*$", "", " ".join(text.split())).split()).strip(" -")
    return text[:80] or None


def time_since(days: int | None, lang: str) -> str | None:
    """"7 months" / "7 mois". None under 3 weeks: the slot makes no sense then."""
    if days is None or days < 21:
        return None
    fr = lang == "fr"
    if days < 60:
        return f"{days // 7} {'semaines' if fr else 'weeks'}"
    if days < 700:
        return f"{round(days / 30.44)} {'mois' if fr else 'months'}"
    return f"{round(days / 365.25)} {'ans' if fr else 'years'}"
