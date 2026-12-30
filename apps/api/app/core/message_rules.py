"""What a patient message may never contain. Used on templates, on staff edits and once more right before sending.

A leaf file: it imports no module, so every module can use it.
"""

import re
import unicodedata

# Ends every text and WhatsApp message we start. Carriers look for the word STOP.
OPT_OUT_LINES = {"en": " Reply STOP to opt out.", "fr": " Répondez STOP pour vous désabonner."}

HIDDEN = "[…]"  # stands where a patient's detail was taken out of a text staff changed

# Prescription-only medicines. Advertising them to the public is not allowed in France (ANSM), botulinum toxin included.
MEDICINES = (
    "botox", "vistabel", "dysport", "azzalure", "bocouture", "xeomin", "nuceiva", "jeuveau", "letybo", "alluzience",
    "relfydess", "daxxify", "botulinum", "toxine botulique", "toxine botulinique", "neurotoxin", "neurotoxine",
    "ozempic", "wegovy", "mounjaro", "zepbound", "saxenda", "semaglutide", "tirzepatide", "liraglutide",
    "kybella", "belkyra", "isotretinoin", "isotretinoine", "accutane", "roaccutane", "tretinoin", "tretinoine",
    "hydroquinone",
)


def plain(text: str) -> str:
    """Lower case, no accents."""
    return unicodedata.normalize("NFKD", text or "").encode("ascii", "ignore").decode().lower()


_MEDICINE = re.compile(r"\b(" + "|".join(re.escape(m).replace(r"\ ", r"\s+") for m in MEDICINES) + r")s?\b")
_SLOT = re.compile(r"\{\s*[A-Za-z_]*\s*\}")


def medicine_named(text: str, ignore: str = "") -> str | None:
    """The first prescription medicine named in the text. `ignore` is the clinic's own name, which may hold one."""
    t = plain(text)
    if ignore:
        t = t.replace(plain(ignore), " ")
    m = _MEDICINE.search(t)
    return m.group(1) if m else None


class MedicineNamed(Exception):
    """A text a person wrote names a prescription medicine. They are asked, and may send it anyway."""

    def __init__(self, medicine: str):
        super().__init__(f'This message names a prescription medicine: "{medicine}"')


def has_unfilled_slot(text: str) -> bool:
    return bool(_SLOT.search(text or ""))
