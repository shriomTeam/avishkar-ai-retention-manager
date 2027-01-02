"""How long a treatment lasts before the client should come back, when the AI is off or unsure.

Each rule: words to look for in the service name (normalized, no accents), the days until the next visit, and a
short reason staff can read. The first rule that matches wins, so specific rules come first. Staff can change every
interval on the Services page; the AI suggestion (ai_agent.suggest_service_intervals) replaces these when it runs.
"""

import re
import unicodedata

_NON_ALNUM = re.compile(r"[^a-z0-9]")


def norm(text) -> str:
    """'Soin du Visage' -> 'soinduvisage'. The key a service is known by, so 'Botox' and 'botox ' are one service."""
    s = unicodedata.normalize("NFKD", str(text or "")).encode("ascii", "ignore").decode().lower()
    return _NON_ALNUM.sub("", s)

ADDON_PREFIXES = ("option", "addon", "supplement", "ajout", "extra", "upgrade")

RULES: list[tuple[tuple[str, ...], int | None, str]] = [
    (("botox", "toxine", "neurotoxin", "dysport", "azzalure", "bocouture", "xeomin", "vistabel"), 90,
     "Neurotoxin results fade after about 3 months"),
    (("skinbooster", "profhilo", "redensity"), 120, "Skin boosters are usually topped up every 4 months"),
    (("filler", "acidehyaluronique", "comblement", "levres", "lips", "rhinomodelation", "volumisation"), 270,
     "Hyaluronic fillers usually last 6 to 12 months"),
    (("epilationlaser", "laserhair", "hairremoval", "lhr", "epilationdefinitive", "epilationlumiere"), 42,
     "Laser hair removal sessions are about 6 weeks apart"),
    (("microneedling", "nanoneedling", "dermapen", "mesotherapie", "biomeso", "pdrn", "polynucleotide", "prx"), 28,
     "Skin renewal series are about 4 weeks apart"),
    (("peel", "peeling"), 28, "A peel is repeated after one skin cycle, about 4 weeks"),
    (("hydrafacial", "hydraface", "korean", "coreen", "soinduvisage", "soinvisage", "facial", "glassskin",
      "microdermabrasion", "nettoyagedepeau", "visage"), 28, "Facials work best once a skin cycle, about 4 weeks"),
    (("prp", "cuirchevelu", "scalp", "cheveux", "capillaire", "hair"), 30, "Scalp treatments are about monthly"),
    (("drainage", "lymphatique", "renatafranca", "pressotherapie"), 14,
     "Lymphatic drainage is done as a series, every 1 to 2 weeks"),
    (("indiba", "radiofrequence", "minceur", "cryo", "cellulite", "ventre", "fesses", "culotte", "cuisses",
      "bodycontouring", "emsculpt", "lipocavitation", "palper"), 14, "Body contouring is done as a series, every 1 to 2 weeks"),
    (("laser", "ipl", "photorajeunissement", "luminotherapie", "led"), 28, "Light treatments are about 4 weeks apart"),
    (("extensioncils", "lashextension", "remplissage"), 21, "Lash extensions are refilled every 2 to 3 weeks"),
    (("rehaussement", "lashlift", "cils", "lash"), 42, "A lash lift lasts about 6 weeks"),
    (("sourcils", "brow", "browlift", "microblading"), 28, "Brows are shaped about every 4 weeks"),
    (("manucure", "pedicure", "ongles", "nails", "vernis", "semipermanent", "gel", "manicure"), 21,
     "Nails are redone every 2 to 3 weeks"),
    (("epilation", "cire", "wax"), 28, "Waxing is about every 4 weeks"),
    (("coloration", "couleur", "balayage", "meches", "colour", "color"), 42, "Hair colour is refreshed every 6 weeks"),
    (("coupe", "brushing", "haircut", "coiffure"), 42, "A haircut is about every 6 weeks"),
    (("massage", "spa", "relaxant", "detente", "modelage"), 30, "A relaxing massage is often monthly"),
    (("vitamin", "iv", "perfusion", "nad"), 30, "IV and vitamin therapy is about monthly"),
    (("consultation", "bilan", "diagnostic", "rendezvousdecouverte"), 14,
     "After a consultation, follow up within 2 weeks to book the treatment"),
]
DEFAULT_DAYS = 42
_DURATION = re.compile(r"\s*[-–(]*\s*\(?\d+\s*h?\s*\d*\s*(min|mn|minutes)?\)?\s*$", re.I)


def is_addon(name: str) -> bool:
    n = norm(name)
    return any(n.startswith(p) for p in ADDON_PREFIXES)


def family_for(name: str, category: str | None) -> str:
    """The group a reminder belongs to. The export's category when there is one ('Soins du Visage Coréen ...'),
    else the service name without its duration ('Ventre - (20min)' -> 'Ventre')."""
    if category and category.strip():
        # "Soin Minceur Corps DEEP COLLAGEN BOOSTER avec la technologie ... / Bilan et Diagnostic (offerts)"
        # -> "Soin Minceur Corps DEEP COLLAGEN BOOSTER": the part a client would recognise
        short = re.split(r"\s+/\s+|\s+(?:avec|with)\s+", category.strip(), maxsplit=1, flags=re.I)[0]
        return (short.strip(" -–") or category.strip())[:200]
    cleaned = _DURATION.sub("", name or "").strip(" -–") or (name or "").strip()
    return cleaned[:200]


def rule_interval(name: str, category: str | None = None) -> tuple[int | None, str]:
    """Days until the next visit, and why. Add-ons have no reminder of their own."""
    if is_addon(name):
        return None, "Add-on to another treatment: no reminder of its own"
    # The service name decides first; the category only when the name says nothing we know.
    for text in (name, f"{name} {category or ''}"):
        joined = norm(text)
        tokens = set(re.findall(r"[a-z0-9]+", _ascii(text)))
        for words, days, why in RULES:
            # short words ("iv", "led", "spa") must be whole words, or "intensive" would mean IV therapy
            if any((w in tokens) if len(w) <= 4 else (w in joined) for w in words):
                return days, why
    return DEFAULT_DAYS, "No rule matched. 6 weeks is a starting point: please check"


def _ascii(text: str) -> str:
    import unicodedata

    return unicodedata.normalize("NFKD", text or "").encode("ascii", "ignore").decode().lower()
