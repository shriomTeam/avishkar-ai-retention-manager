"""Which category a patient falls in, and the ladder from the most specific segment to the universal one.

Everything here runs in our own code. A clinic's service name is free text and may name a medicine, so it is turned into
one of a fixed list of treatments. Only that code, and never the clinic's own words, is used from here on.
"""

import re
from dataclasses import dataclass
from datetime import datetime
from typing import get_args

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


@dataclass(frozen=True)
class Traits:
    treatment: str | None = None
    window: str | None = None
    tier: str | None = None
    injector: bool = False

    @property
    def category(self) -> str | None:
        return TREATMENTS[self.treatment].category if self.treatment else None


def traits(treatment: str | None, last_visit_at: datetime | None, visits: int, injector: bool, now: datetime) -> Traits:
    days = (now - last_visit_at).days if last_visit_at else None
    return Traits(treatment, lapse_window(days), visit_tier(visits), injector)


UNIVERSAL = "universal"


def ladder(t: Traits) -> list[tuple[int, str]]:
    """(level, segment key), most specific first. A level the patient has no data for is left out."""
    out: list[tuple[int, str]] = []
    if t.treatment and t.window and t.tier:
        key = f"{t.treatment}|{t.window}|{t.tier}"
        if t.injector:
            out.append((1, f"{key}|injector"))
        out.append((2, key))
    if t.category and t.window:
        out.append((3, f"{t.category}|{t.window}"))
    if t.category:
        out.append((4, t.category))
    out.append((5, UNIVERSAL))
    return out


def parse_key(level: int, key: str) -> dict:
    """A segment key back into its fixed fields. Raises ValueError for anything that is not a real segment."""
    parts = key.split("|")
    windows, categories = {w for _, w in WINDOWS} | {"12m+"}, {i.category for i in TREATMENTS.values()}
    if level == 5 and parts == [UNIVERSAL]:
        return {}
    if level == 4 and len(parts) == 1 and parts[0] in categories:
        return {"category": parts[0]}
    if level == 3 and len(parts) == 2 and parts[0] in categories and parts[1] in windows:
        return {"category": parts[0], "lapse_window": parts[1]}
    if level in (1, 2) and len(parts) == (4 if level == 1 else 3) and parts[0] in TREATMENTS and parts[1] in windows \
            and parts[2] in ("t1", "t2", "t3") and (level == 2 or parts[3] == "injector"):
        return {"treatment": parts[0], "category": TREATMENTS[parts[0]].category, "lapse_window": parts[1],
                "visit_tier": parts[2], "injector_on_record": level == 1}
    raise ValueError("Unknown segment")


def treatment_name(code: str | None, lang: str) -> str:
    info = TREATMENTS.get(code or "")
    if info is None or info.sensitive:
        return NEUTRAL[lang]
    return info.fr if lang == "fr" else info.en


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
