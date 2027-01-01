"""The one-to-one outreach email: what actually lands in the inbox."""

from datetime import datetime, timezone

from app.modules import actions
from app.modules.outreach import service as out_service
from app.modules.outreach import unsubscribe

NOON = datetime(2026, 11, 28, 19, 0, tzinfo=timezone.utc)
DRAFT = ("Hi Nora,\n\nIt has been a while since your last Lip Filler visit, and we would love to see you again.\n\n"
         "Reply to this email and we will find a time that suits you.\n\nDeep Beauty Studio")


def test_every_paragraph_of_the_draft_becomes_one(db, tenant, make_patient):
    text, extra = out_service.email_parts(tenant, make_patient(first_name="Nora"), DRAFT, "")
    assert extra["html"].count('<p style="margin:0 0 16px">') == 4  # greeting, two paragraphs, sign-off
    assert '<p style="margin:0 0 16px">Hi Nora,</p>' in extra["html"]
    assert text.startswith("Hi Nora,\n\nIt has been a while")  # the blank lines survive for plain-text readers


def test_a_one_block_draft_still_lands_as_one_paragraph(db, tenant, make_patient):
    text, extra = out_service.email_parts(tenant, make_patient(), "One line only.", "")
    assert extra["html"].count('<p style="margin:0 0 16px">') == 1 and text.startswith("One line only.")


def test_the_footer_carries_the_clinic_address_and_our_own_unsubscribe_link(db, tenant, make_patient):
    p = make_patient()
    text, extra = out_service.email_parts(tenant, p, DRAFT, "")
    assert tenant.name in text and (tenant.location or "") in text
    assert extra["own_unsubscribe"] is True  # so SendGrid appends no footer of its own
    assert extra["headers"]["List-Unsubscribe-Post"] == "List-Unsubscribe=One-Click"
    token = extra["headers"]["List-Unsubscribe"].strip("<>").rsplit("/", 1)[-1]
    assert unsubscribe.read_token(token) == (tenant.id, p.id)
    assert f"/unsubscribe/{token}" in extra["html"] and "Unsubscribe" in text


def test_a_name_with_html_in_it_cannot_break_the_message(db, tenant, make_patient):
    _, extra = out_service.email_parts(tenant, make_patient(first_name="<script>"), "Hi <script>alert(1)</script>", "")
    assert "<script>" not in extra["html"] and "&lt;script&gt;" in extra["html"]


def test_demo_mode_is_unmistakable_without_marking_the_greeting(db, tenant, make_patient):
    p = make_patient(first_name="Nora", last_name="Tate")
    text, extra = out_service.email_parts(tenant, p, DRAFT, "[Demo \u00b7 Nora Tate] ")
    assert text.startswith("[DEMO MODE] This message was written for Nora Tate")
    assert p.email in text and "Nothing was sent to them." in text  # it names the address it did not go to
    assert "Demo mode" in extra["html"] and "border-left:5px solid" in extra["html"]  # a banner, not a grey line
    assert "[Demo \u00b7 Nora Tate] Hi Nora" not in text and "Hi Nora," in text  # but not on the client's greeting


def test_the_demo_unsubscribe_link_cannot_opt_the_real_patient_out(db, tenant, make_patient):
    p = make_patient()
    _, extra = out_service.email_parts(tenant, p, DRAFT, "[Demo] ")
    assert f"/unsubscribe/{unsubscribe.TEST_TOKEN}" in extra["html"]
    assert unsubscribe.confirm(db, unsubscribe.TEST_TOKEN)["test"] is True
    assert p.email_opted_out_at is None


def test_a_sent_email_keeps_the_label_in_the_subject_only(db, tenant, make_patient, monkeypatch):
    sent = []

    class Rec:
        name = "mock"

        def send(self, to, subject, body, from_name, from_email=None, **kw):
            sent.append({"to": to, "subject": subject, "body": body, **kw})
            return "id-1"

    monkeypatch.setattr(out_service, "get_email_provider", lambda: Rec())
    tenant.settings = {**(tenant.settings or {}), "demo_mode": True, "demo_email": "owner@example.com"}
    p = make_patient(first_name="Nora", last_name="Tate")
    a = actions.create_action(db, p, "reactivation", priority=80, channel="email")
    actions.apply_draft(db, a, action_text="x", body=DRAFT, subject="We have missed you", call_script=None,
                        sentiment="neutral", channel=None, model="t", fallback=False)
    actions.approve(db, tenant.id, a.id, "owner@example.com")
    assert out_service.send_action(db, a.id, NOON) == "sent"
    assert sent[0]["to"] == "owner@example.com"
    assert sent[0]["subject"].startswith("[Demo \u00b7 Nora Tate] ")
    assert not sent[0]["body"].startswith("[Demo")
    assert sent[0]["html"].startswith("<!doctype html>")


ONE_BLOCK = ("Hi Nora, we hope you are doing well. It has been some time since your last visit with us for Lip "
             "Filler, and we wanted to reach out and say hello. We truly value having you as a client at Deep Beauty "
             "Studio and would love to see you again soon. If you are ready to schedule your next appointment, "
             "please simply reply to this email and our team will be happy to help. We look forward to hearing from "
             "you soon. Deep Beauty Studio")


def test_a_draft_written_as_one_block_is_grouped_into_paragraphs(db, tenant, make_patient):
    _, extra = out_service.email_parts(tenant, make_patient(), ONE_BLOCK, "")
    assert extra["html"].count('<p style="margin:0 0 16px">') == 3  # six sentences, two to a paragraph
    assert "Hi Nora, we hope you are doing well." in extra["html"]


def test_a_full_stop_inside_a_name_or_an_abbreviation_does_not_break_a_paragraph(db, tenant, make_patient):
    text = ("Hi Nora, Dr. Patel is back from leave and has room this month. We would love to see you for your next "
            "Lip Filler session, e.g. any afternoon next week. Reply to this email and we will book it for you. "
            "We look forward to seeing you again soon at the studio. Deep Beauty Studio")
    paras = out_service._paragraphs(text)
    assert all("Dr." not in p or "Dr. Patel" in p for p in paras)
    assert any("e.g. any afternoon" in p for p in paras)


def test_a_short_note_is_left_as_it_was_written(db, tenant, make_patient):
    short = "Hi Nora. We miss you. Come back soon. Deep Beauty Studio"
    assert out_service._paragraphs(short) == [short]
