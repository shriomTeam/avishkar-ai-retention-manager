"""Automatic checks on every template, before an admin sees it and again when they approve it."""

import re
from difflib import SequenceMatcher
from typing import get_args

from app.core.message_rules import HIDDEN, medicine_named, plain
from app.modules.ai_agent import Slot

SLOTS = (*get_args(Slot), "service_name")  # the last one only in messages written by hand: the AI is not offered it
LIMITS = {"sms": 260, "email": 1500, "whatsapp": 600, "call": 900}  # characters, slots included; the system adds the opt-out line to a text
SUBJECT_LIMIT = 80
NEAR_DUPLICATE = 0.92

_BRACES = re.compile(r"\{([^{}]*)\}")
_CLAIM = re.compile(r"\bguarante|\bgaranti|\bpermanent|\bcures?\b|\bgueri|risk.?free|sans (aucun )?risque|painless|sans douleur|"
                    r"clinically|cliniquement|\bproven\b|prouve|\bbest results|meilleurs? resultats?|\bsafe(st)?\b|miracle")
_OFFER = re.compile(r"[$€£%]|(?<!feel )\bfree\b|\bgratuit|\boffert|discount|\bremise\b|\breduction|\bpromo|special offer|offre speciale|\bdeal\b")
_OPT_OUT = re.compile(r"\bstop\b|unsubscribe|opt.?out|desabonn|desinscri")
_NAMED_GREETING = re.compile(r"^\s*(?:Hi|Hello|Hey|Dear|Bonjour|Salut|Cher|Chère)\s+[A-ZÀ-Ý][a-zà-ÿ]+")
_SIDE_BY_SIDE = re.compile(r"\}\s*\{")
_CONTACT = re.compile(r"https?:|www\.|@|\.(com|fr|net|org)\b")
_WORDS = {"fr": {"le", "la", "les", "vous", "votre", "nous", "pour", "chez", "de", "du", "et", "est", "un", "une", "ce", "avec"},
          "en": {"the", "you", "your", "we", "to", "for", "at", "and", "is", "it", "a", "this", "with", "of", "would"}}


def slots_in(*texts: str | None) -> list[str]:
    """The slots a template uses, in a stable order. These are its required slots."""
    found = {m for t in texts for m in _BRACES.findall(t or "")}
    return [s for s in SLOTS if s in found]


def problems(*, subject: str | None, body: str, channel: str, language: str, others: list[str] = ()) -> list[str]:
    """Why this text may not be a template, in plain words. Empty when it passes."""
    out = []
    body, subject = (body or "").strip(), (subject or "").strip()
    text = f"{subject}\n{body}"
    unknown = sorted({m for m in _BRACES.findall(text) if m not in SLOTS})
    bare = _BRACES.sub(" ", text)
    low = plain(bare)
    if not body:
        return ["The message is empty"]
    if unknown:
        out.append(f"Unknown detail: {', '.join(unknown)}")
    if HIDDEN in text:
        out.append(f"Write something in place of {HIDDEN}")
    if "{" in bare or "}" in bare:
        out.append("A curly brace is not closed")
    if "first_name" not in slots_in(body):
        out.append("The greeting must use {first_name}")
    if "clinic_name" not in slots_in(body):
        out.append("The sender is missing: use {clinic_name}")
    if medicine_named(bare):
        out.append(f"Names a prescription medicine: {medicine_named(bare)}")
    if _NAMED_GREETING.search(body):
        out.append("Greets a person by name instead of using {first_name}")
    if _CONTACT.search(low):
        out.append("Holds a link or an address: use {booking_link}")
    if re.search(r"\d", bare):
        out.append("Holds a digit: no dates, phone numbers, prices or counts")
    if _CLAIM.search(low):
        out.append("Makes a medical claim or a promise")
    if _OFFER.search(low):
        out.append("Holds an offer or a price")
    if _OPT_OUT.search(low):
        out.append("Holds its own opt-out line: the system adds it")
    if len(body) > LIMITS[channel]:
        out.append(f"Longer than {LIMITS[channel]} characters")
    if channel == "email" and not subject:
        out.append("The email has no subject")
    if channel == "whatsapp":  # Meta turns these down
        if _SIDE_BY_SIDE.search(body):
            out.append("WhatsApp needs words between two details")
        if body.startswith("{"):
            out.append("A WhatsApp message may not start with a detail")
        if re.search(r"\n\s*\n|\t", body):
            out.append("A WhatsApp message may not hold empty lines")
    if channel == "call" and {"booking_link", "review_link"} & set(slots_in(body)):
        out.append("A call script cannot hold a link")
    if channel != "email" and subject:
        out.append("A call script has no subject" if channel == "call" else "A text message has no subject")
    if len(subject) > SUBJECT_LIMIT or "\n" in subject:
        out.append(f"The subject must be one line of at most {SUBJECT_LIMIT} characters")
    words = re.findall(r"[a-zà-ÿ]+", bare.lower())
    hits = {lang: sum(w in ws for w in words) for lang, ws in _WORDS.items()}
    if hits[language] <= hits["en" if language == "fr" else "fr"]:
        out.append("Does not look like " + ("French" if language == "fr" else "English"))
    if any(SequenceMatcher(None, plain(body), plain(o)).ratio() >= NEAR_DUPLICATE for o in others):
        out.append("Almost the same as another message for these patients")
    return out
