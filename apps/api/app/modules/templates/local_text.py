"""Text written by our own code for one patient: the summary staff read, the standard call script for a clinic without an
approved one, and the brand voice preview.

No AI, and never sent to a patient: texts and emails come from approved templates only (see service.py).
"""

from dataclasses import dataclass

from app.modules import brand


@dataclass(frozen=True)
class LocalDraft:
    action_text: str  # one short line for staff
    sms: str
    email_subject: str
    email_body: str
    call_summary: str  # for staff: why this patient needs a call
    call_script: str


def local_draft(facts: dict, voice: "brand.BrandVoice | None" = None) -> LocalDraft:
    """Text for one patient from fixed sentences, with the clinic's greeting and sign-off."""
    voice = voice or brand.BrandVoice()
    if str(facts.get("kind", "")).startswith("nurture_"):
        return _fallback_nurture(facts, voice)
    if facts.get("language") == "fr":
        return _fallback_draft_fr(facts, voice)
    name, clinic = facts["patient_first_name"] or "there", facts["clinic_name"]
    hi = brand.greeting_line(voice, name)
    treat = facts["main_treatment"] or "your next visit"
    if facts["kind"] == "review_request":
        link = f": {facts['review_url']}" if facts.get("review_url") else "."
        sms = f"{hi} thank you for visiting {clinic}. If you have a minute, we would value an honest review{link}"
    elif facts["kind"] == "membership_upsell":
        sms = f"{hi} thank you for being a regular at {clinic}."
    elif facts["kind"] == "package_expiry":
        sms = f"{hi} you still have sessions left on your package at {clinic}. Reply and we will find you a time before it expires."
    elif facts["kind"] == "recall":
        sms = f"{hi} it is time for {treat} at {clinic}. Reply to this message and we will find a time that suits you."
    else:
        sms = f"{hi} we miss you at {clinic}. Reply to this message and we will help you book {treat}."
    action_text = {"review_request": "Review request message", "membership_upsell": "Membership pitch at the next visit"}.get(
        facts["kind"], "Message with a re-booking offer")
    call_summary = f"{name} has not visited recently. {facts['context']}"
    call_script = (f"Hello {name}, this is {clinic}. We noticed it has been a while and wanted to check in. "
                   f"Would you like help booking {treat}? Thank you, and have a lovely day.")
    if facts["kind"] == "membership_upsell":  # for staff at check-in, not for the patient
        call_summary = f"{name} is a regular and is not on a membership. {facts['context']}"
        call_script = (f"At check-in: thank {name} for being a regular. Mention that a membership may suit how often they visit. "
                       "Offer to explain the options after the treatment. Do not push. Share prices only from the clinic's price list.")
    rest = sms[len(hi) + 1:]  # the email starts the sentence on its own line, so it gets a capital letter
    return LocalDraft(
        action_text=action_text, sms=sms,
        email_subject=f"Thank you for visiting {clinic}" if facts["kind"] == "review_request" else f"We would love to see you at {clinic}",
        email_body=f"{hi}\n\n{rest[:1].upper()}{rest[1:]}\n\n{brand.sign_off_line(voice, clinic)}",
        call_summary=call_summary, call_script=call_script,
    )


def _fallback_draft_fr(facts: dict, voice: "brand.BrandVoice") -> LocalDraft:
    """The French version."""
    name, clinic = facts["patient_first_name"] or "", facts["clinic_name"]
    hi = brand.greeting_line(voice, name, "fr")
    treat = facts["main_treatment"] or "votre prochaine visite"
    if facts["kind"] == "review_request":
        link = f" : {facts['review_url']}" if facts.get("review_url") else "."
        sms = f"{hi} merci de votre visite chez {clinic}. Si vous avez une minute, nous aimerions avoir votre avis sincère{link}"
    elif facts["kind"] == "membership_upsell":
        sms = f"{hi} merci de votre fidélité chez {clinic}."
    elif facts["kind"] == "package_expiry":
        sms = f"{hi} il vous reste des séances sur votre forfait chez {clinic}. Répondez-nous et nous trouverons un créneau avant son expiration."
    elif facts["kind"] == "recall":
        sms = f"{hi} il est temps de prévoir {treat} chez {clinic}. Répondez à ce message et nous trouverons un moment qui vous convient."
    else:
        sms = f"{hi} vous nous manquez chez {clinic}. Répondez à ce message et nous vous aiderons à réserver {treat}."
    action_text = {"review_request": "Message de demande d'avis", "membership_upsell": "Proposition d'abonnement à la prochaine visite"}.get(
        facts["kind"], "Message avec une offre de nouveau rendez-vous")
    who = name or "Le patient"
    call_summary = f"{who} n'est pas venu récemment. {facts['context']}"
    call_script = (f"Bonjour {name}, ici {clinic}. Nous avons remarqué que cela fait un moment et voulions prendre de vos nouvelles. "
                   f"Souhaitez-vous de l'aide pour réserver {treat} ? Merci, et très bonne journée.")
    if facts["kind"] == "membership_upsell":  # for staff at check-in, not for the patient
        call_summary = f"{who} est un habitué et n'a pas d'abonnement. {facts['context']}"
        call_script = (f"À l'accueil : remerciez {name} de sa fidélité. Dites qu'un abonnement peut convenir à sa fréquence de visite. "
                       "Proposez d'expliquer les options après le soin. N'insistez pas. Ne donnez des prix que ceux de la liste de la clinique.")
    rest = sms[len(hi) + 1:]
    return LocalDraft(
        action_text=action_text, sms=sms,
        email_subject=f"Merci de votre visite chez {clinic}" if facts["kind"] == "review_request" else f"Nous serions ravis de vous voir chez {clinic}",
        email_body=f"{hi}\n\n{rest[:1].upper()}{rest[1:]}\n\n{brand.sign_off_line(voice, clinic, 'fr')}",
        call_summary=call_summary, call_script=call_script,
    )


MONTHS_FR = ("janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août", "septembre", "octobre",
             "novembre", "décembre")
MONTHS_EN = ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
             "November", "December")


def _say_date(iso: str | None, lang: str) -> str | None:
    from datetime import date

    try:
        d = date.fromisoformat(iso or "")
    except ValueError:
        return None
    return f"{d.day} {MONTHS_FR[d.month - 1]}" if lang == "fr" else f"{d.day} {MONTHS_EN[d.month - 1]}"


def _fallback_nurture(facts: dict, voice: "brand.BrandVoice") -> LocalDraft:
    """Templates for the nurture steps, in the clinic language."""
    fr = facts.get("language") == "fr"
    n = facts.get("nurture") or {}
    name, clinic, kind = facts["patient_first_name"] or "", facts["clinic_name"], facts["kind"]
    hi = brand.greeting_line(voice, name, "fr" if fr else "en")
    treat = n.get("treatment") or facts.get("main_treatment") or ("votre soin" if fr else "your treatment")
    due = _say_date(n.get("due_on"), "fr" if fr else "en")
    book = facts.get("booking_url")
    late = (n.get("days_until_due") or 0) < 0  # first reminder for a client who is already past due
    if fr:
        cta = f"Réservez ici : {book}" if book else "Répondez à ce message et nous vous trouverons un créneau."
        if kind == "nurture_thanks":
            nxt = f" Pour de meilleurs résultats, la prochaine séance est conseillée vers le {due}." if due else ""
            sms = f"{hi} merci pour votre visite chez {clinic} ({treat}).{nxt} {cta if due else ''}".strip()
            subject, action_text = f"Merci de votre visite chez {clinic}", "Message de remerciement après la visite"
        elif kind == "nurture_followup":
            sms = f"{hi} petit rappel de {clinic} : c'est le bon moment pour votre prochaine séance de {treat}. {cta}"
            subject, action_text = f"Votre prochaine séance chez {clinic}", "Relance pour reprendre rendez-vous"
        else:
            when = " dès maintenant" if late else (f" vers le {due}" if due else " bientôt")
            sms = f"{hi} votre prochaine séance de {treat} est conseillée{when}. {cta}"
            subject, action_text = f"Votre prochaine séance de {treat}", "Rappel : soin bientôt à renouveler"
        who = name or "Le patient"
        call_summary = f"{who} n'a pas repris rendez-vous pour {treat}. {facts.get('context', '')}".strip()
        call_script = (f"Bonjour {name}, ici {clinic}. Nous vous appelons car votre prochaine séance de {treat} était conseillée"
                       f"{' vers le ' + due if due else ''}. Souhaitez-vous que l'on vous réserve un créneau ? Merci et belle journée.")
        sign = brand.sign_off_line(voice, clinic, "fr")
    else:
        cta = f"Book here: {book}" if book else "Reply to this message and we will find you a time."
        if kind == "nurture_thanks":
            nxt = f" For the best results, your next session is best around {due}." if due else ""
            sms = f"{hi} thank you for visiting {clinic} for your {treat}.{nxt} {cta if due else ''}".strip()
            subject, action_text = f"Thank you for visiting {clinic}", "Thank-you message after the visit"
        elif kind == "nurture_followup":
            sms = f"{hi} a quick note from {clinic}: now is a good time for your next {treat}. {cta}"
            subject, action_text = f"Your next visit at {clinic}", "Follow-up to rebook"
        else:
            when = " now" if late else (f" around {due}" if due else " soon")
            sms = f"{hi} your next {treat} is due{when}. {cta}"
            subject, action_text = f"Time for your next {treat}", "Reminder: treatment coming due"
        call_summary = f"{name or 'The patient'} has not rebooked {treat}. {facts.get('context', '')}".strip()
        call_script = (f"Hello {name}, this is {clinic}. We are calling because your next {treat} was due"
                       f"{' around ' + due if due else ''}. Would you like us to book a time for you? Thank you, and have a lovely day.")
        sign = brand.sign_off_line(voice, clinic)
    rest = sms[len(hi) + 1:]
    return LocalDraft(action_text=action_text, sms=sms,
                 email_subject=subject[:80], email_body=f"{hi}\n\n{rest[:1].upper()}{rest[1:]}\n\n{sign}",
                 call_summary=call_summary, call_script=call_script)


# ---------- brand voice preview (Settings › Brand voice) ----------

# A made-up patient. A preview never reads or sends real patient data.
SAMPLE = {"patient_first_name": "Sarah", "main_treatment": "HydraFacial", "context": ""}


def preview_voice(voice: "brand.BrandVoice", clinic_name: str, booking_url: str | None, review_url: str | None,
                  scenario: str) -> dict:
    """Sample messages for a made-up patient, with the greeting and sign-off on screen. No AI, nothing stored or sent."""
    if scenario == "reply":
        book = f" You can also book here: {booking_url}" if booking_url else " Which day suits you? The team will confirm."
        sms = f"{brand.greeting_line(voice, 'Sarah')} we would love to see you.{book}"
        return {"ai": False, "scenario": scenario, "patient_message": "Hi! Could I come in for a facial next week?",
                "sms": sms, "needs_human": False}
    d = local_draft({**SAMPLE, "clinic_name": clinic_name, "booking_url": booking_url, "review_url": review_url,
                     "kind": scenario}, voice)
    return {"ai": False, "scenario": scenario, "sms": d.sms, "email": {"subject": d.email_subject, "body": d.email_body}}
