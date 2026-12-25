"""French patient messages: the clinic language, French footers and HELP, French STOP words, and display translation."""

from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
from sqlalchemy import select

from app.modules import actions, ai_agent, brand, outreach
from app.modules.ai_agent import service as ai_service
from app.modules.outreach import Message
from app.modules.outreach import service as out_service
from app.modules.templates.local_text import local_draft
from app.modules.tenancy import merge_settings, read_settings, tenant_lang
from app.modules.translation import translate_for_display

NOON = datetime(2026, 11, 28, 17, 0, tzinfo=timezone.utc)  # 10:00 in Phoenix


@pytest.fixture
def french(db, tenant):
    merge_settings(db, tenant, {"language": "fr"})
    return tenant


def sent_action(db, tenant, make_patient):
    p = make_patient()
    a = actions.create_action(db, p, "reactivation", channel="sms", source="manual")
    actions.apply_draft(db, a, action_text="x", body=None, subject=None, call_script=None,
                        sentiment="neutral", channel=None, model="t", fallback=False)
    actions.approve(db, tenant.id, a.id, "staff@example.com", body="Bonjour Ana, vous nous manquez.")
    return a, p


# ---------- the clinic language ----------

def test_language_defaults_to_english_and_ignores_bad_values(db, tenant):
    assert tenant_lang(tenant) == "en" and read_settings(tenant)["language"] == "en"
    merge_settings(db, tenant, {"language": "de"})
    assert tenant_lang(tenant) == "en"
    merge_settings(db, tenant, {"language": "fr"})
    assert tenant_lang(tenant) == "fr" and read_settings(tenant)["language"] == "fr"


# ---------- footers and HELP ----------

def test_french_clinic_text_ends_with_the_french_stop_footer(db, french, make_patient):
    a, p = sent_action(db, french, make_patient)
    assert outreach.send_action(db, a.id, NOON) == "sent"
    msg = db.scalar(select(Message).where(Message.patient_id == p.id))
    assert msg.body.endswith("Répondez STOP pour vous désabonner.")  # the word STOP stays, carriers look for it


def test_english_clinic_is_unchanged(db, tenant, make_patient):
    a, p = sent_action(db, tenant, make_patient)
    outreach.send_action(db, a.id, NOON)
    assert db.scalar(select(Message).where(Message.patient_id == p.id)).body.endswith("Reply STOP to opt out.")


def test_french_help_text(db, french, make_patient, monkeypatch):
    sent = []
    monkeypatch.setattr(out_service, "get_sms_provider",
                        lambda: SimpleNamespace(name="spy", send=lambda to, body, frm: sent.append(body) or "id-1"))
    p = make_patient()
    assert outreach.record_inbound_sms(db, french.sms_from_number, p.phone, "AIDE", "SM-1") == "help"
    assert "répondez ici" in sent[0] and "STOP" in sent[0] and french.name in sent[0]


def test_footer_is_hidden_in_the_conversation_for_both_languages(db, french, make_patient):
    from app.modules.outreach import conversations

    a, p = sent_action(db, french, make_patient)
    outreach.send_action(db, a.id, NOON)
    msg = db.scalar(select(Message).where(Message.patient_id == p.id))
    assert conversations._text(msg) == "Bonjour Ana, vous nous manquez."


# ---------- French words from patients ----------

@pytest.mark.parametrize("word", ["STOP", "arrêt", "Arrêt", "ARRET", "arrêtez", "désabonner", "Désabonnement"])
def test_opt_out_words(word):
    assert ai_agent.keyword_intent(word) == "opt_out"


def test_help_and_start_words_in_french():
    assert ai_agent.keyword_intent("aide") == "help"
    assert ai_agent.keyword_intent("COMMENCER") == "opt_in"
    assert ai_agent.keyword_intent("Bonjour, avez-vous une place vendredi ?") is None


def test_stop_in_french_opts_the_patient_out(db, french, make_patient):
    p = make_patient()
    assert outreach.record_inbound_sms(db, french.sms_from_number, p.phone, "Arrêt", "SM-1") == "opted_out"
    db.refresh(p)
    assert p.sms_opt_in is False


@pytest.mark.parametrize("text", [
    "Je suis enceinte, est-ce sûr ?", "J'ai une réaction allergique", "Combien coûte le Botox ?",
    "Je voudrais un remboursement", "Je dois annuler mon rendez-vous", "J'ai très mal depuis hier",
    "Je vais appeler mon avocat", "Mon visage est gonflé"])
def test_french_sensitive_replies_need_a_person(text, monkeypatch):
    assert ai_service.SENSITIVE.search(text)
    monkeypatch.setattr(ai_service, "_generate", lambda *a, **k: ai_service.ReplyDraft(sms="Bien sûr.", needs_human=False, reason="x"))
    monkeypatch.setattr(ai_service, "get_settings", lambda: SimpleNamespace(ai_enabled=True, gcp_project="p", ai_patient_data_allowed=True))
    d = ai_agent.draft_reply({"patient_message": text, "language": "fr"})
    assert d.needs_human is True


def test_a_plain_french_booking_message_is_not_sensitive():
    assert not ai_service.SENSITIVE.search("Bonjour, avez-vous de la place vendredi prochain ?")


# ---------- the language of prompts and of our own text ----------

def test_french_clinic_gets_a_french_rule_in_the_prompt():
    assert "French" in ai_service.with_language("SYSTEM", "fr")
    assert ai_service.with_language("SYSTEM", "en") == "SYSTEM"


def test_local_text_is_french_for_a_french_clinic():
    facts = {"patient_first_name": "Ana", "clinic_name": "Clinique Test", "main_treatment": "HydraFacial", "kind": "recall",
             "review_url": None, "context": "x", "language": "fr"}
    d = local_draft(facts, brand.BrandVoice())
    assert d.sms.startswith("Bonjour Ana,") and "chez Clinique Test" in d.sms
    assert "Cordialement" in d.email_body


def test_local_text_keeps_the_clinic_own_greeting():
    facts = {"patient_first_name": "Ana", "clinic_name": "C", "main_treatment": None, "kind": "reactivation", "review_url": None,
             "context": "x", "language": "fr"}
    d = local_draft(facts, brand.BrandVoice(greeting="Salut"))
    assert d.sms.startswith("Salut Ana,")


def test_local_text_is_english_without_a_language():
    facts = {"patient_first_name": "Ana", "clinic_name": "C", "main_treatment": None, "kind": "reactivation", "review_url": None,
             "context": "x"}
    assert "we miss you" in local_draft(facts, brand.BrandVoice()).sms


# ---------- display translation ----------

def test_translation_is_made_once_and_kept(db, tenant, monkeypatch, patient_ai):
    calls = []

    def fake(texts, lang):
        calls.append(list(texts))
        return [f"FR:{t}" for t in texts]

    monkeypatch.setattr(ai_agent, "translate_texts", fake)
    first = translate_for_display(db, tenant.id, ["Hello Ana", "Hello Ana", "See you soon", ""])
    assert first == {"Hello Ana": "FR:Hello Ana", "See you soon": "FR:See you soon"}
    assert calls == [["Hello Ana", "See you soon"]]
    again = translate_for_display(db, tenant.id, ["Hello Ana", "New text"])
    assert again["Hello Ana"] == "FR:Hello Ana" and calls[1] == ["New text"]  # only the new text goes to the AI


def test_translation_failure_shows_the_original(db, tenant, monkeypatch, patient_ai):
    def boom(texts, lang):
        raise RuntimeError("AI off")

    monkeypatch.setattr(ai_agent, "translate_texts", boom)
    assert translate_for_display(db, tenant.id, ["Hello"]) == {}


def test_translation_is_kept_per_clinic(db, tenant, monkeypatch, patient_ai):
    from app.modules.tenancy import create_tenant_with_owner

    other = create_tenant_with_owner(db, "Other", "X", "o2-x@example.com", "Owner")
    monkeypatch.setattr(ai_agent, "translate_texts", lambda texts, lang: [f"FR:{t}" for t in texts])
    translate_for_display(db, tenant.id, ["Hello"])
    monkeypatch.setattr(ai_agent, "translate_texts", lambda texts, lang: [f"AUTRE:{t}" for t in texts])
    assert translate_for_display(db, other.id, ["Hello"]) == {"Hello": "AUTRE:Hello"}


def test_style_guide_uses_bonjour_for_a_french_clinic_with_the_default_greeting():
    voice = brand.BrandVoice()
    assert '"Bonjour"' in brand.style_guide(voice, "C", "fr") and '"Bonjour Sarah,"' in brand.style_guide(voice, "C", "fr")
    assert f'"{voice.greeting}"' in brand.style_guide(voice, "C")  # English clinics are unchanged
    own = brand.BrandVoice(greeting="Salut")
    assert '"Salut"' in brand.style_guide(own, "C", "fr")


def test_settings_save_changes_the_message_language_and_reports_it(db, tenant):
    from app.modules import tenancy

    def save(lang):
        return tenancy.update_settings(
            db, tenant, name=tenant.name, location=tenant.location, timezone=tenant.timezone,
            sms_from_number=tenant.sms_from_number, hipaa_baa_signed_at=None, rules={"language": lang})

    assert save("en") == []  # English is already the default: nothing changed
    assert save("fr") == ["language"] and tenant_lang(tenant) == "fr"
    assert save("en") == ["language"] and tenant_lang(tenant) == "en"


def test_settings_request_accepts_only_known_languages():
    from pydantic import ValidationError

    from app.modules.tenancy.router import SettingsBody

    base = dict(name="C", timezone="America/Phoenix", dormant_days=60, today_digest_size=8,
                max_messages_per_patient_per_7d=2)
    assert SettingsBody(**base, language="fr").language == "fr"
    assert SettingsBody(**base).language is None  # not sent: leave as it is
    with pytest.raises(ValidationError):
        SettingsBody(**base, language="de")


def test_translation_can_go_to_english_and_is_kept_per_language(db, tenant, monkeypatch, patient_ai):
    seen = []

    def fake_generate(schema, system, facts, max_tokens=2048, *, patient_data):
        seen.append(system)
        return schema(items=[f"{'EN' if 'into English' in system else 'FR'}:{t}" for t in facts["texts"]])

    monkeypatch.setattr(ai_service, "_generate", fake_generate)
    monkeypatch.setattr(ai_service, "get_settings", lambda: SimpleNamespace(ai_enabled=True, gcp_project="p", ai_patient_data_allowed=True))
    assert translate_for_display(db, tenant.id, ["Bonjour Ana"], "en") == {"Bonjour Ana": "EN:Bonjour Ana"}
    assert translate_for_display(db, tenant.id, ["Bonjour Ana"], "fr") == {"Bonjour Ana": "FR:Bonjour Ana"}  # not the English one
    assert translate_for_display(db, tenant.id, ["Bonjour Ana"], "en") == {"Bonjour Ana": "EN:Bonjour Ana"}
    assert len(seen) == 2 and "into English" in seen[0] and "into French" in seen[1]
