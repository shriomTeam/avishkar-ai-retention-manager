"""The only prompt behind patient outreach: "write a template for this category".

`TemplateSpec` is an allowlist. Every field is a fixed choice or a small number, so there is no place to put a name, a
date, a note, a clinic or an id, and an unknown field raises. The AI returns text with slots such as {first_name}; our
own code fills them later, one patient at a time, without the AI (see the templates module).
"""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

Purpose = Literal["reactivation", "thanks", "reminder", "followup", "review", "package"]
Channel = Literal["sms", "email", "whatsapp", "call"]
Language = Literal["en", "fr"]
Category = Literal["injectables", "skin", "body", "laser", "hair", "beauty", "wellness", "medical", "other"]
Treatment = Literal[
    "antiwrinkle", "filler", "skin_booster", "facial", "peel", "skin_renewal", "body_contouring", "lymphatic_massage",
    "laser_hair_removal", "light_therapy", "scalp_care", "haircare", "lashes", "brows", "nails", "waxing", "massage",
    "iv_therapy", "weight_loss", "consultation", "other"]
LapseWindow = Literal["0-3m", "3-6m", "6-9m", "9-12m", "12m+"]
VisitTier = Literal["t1", "t2", "t3"]  # 1 visit | 2 to 4 | 5 or more
Slot = Literal["first_name", "clinic_name", "injector_name", "treatment_name", "time_since_visit", "booking_link", "review_link"]


class TemplateSpec(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    purpose: Purpose
    channel: Channel
    language: Language
    category: Category | None = None
    sensitive: bool = True  # the treatment may not be named to the AI
    treatment: Treatment | None = None
    lapse_window: LapseWindow | None = None
    visit_tier: VisitTier | None = None
    injector_on_record: bool = False
    missed_last_visit: bool = False
    slots: tuple[Slot, ...] = Field(min_length=1, max_length=7)
    max_characters: int = Field(ge=80, le=1500)
    count: int = Field(ge=1, le=3)

    @model_validator(mode="after")
    def _treatment_needs_the_tier(self):
        if self.sensitive and self.treatment is not None:
            raise ValueError("a sensitive treatment is never named in a prompt")
        return self


class TemplateDraft(BaseModel):
    subject: str = Field(description="Email subject, max 80 characters. Empty for a text message")
    body: str = Field(description="The message with its slots in curly braces")


class TemplateDrafts(BaseModel):
    drafts: list[TemplateDraft]


class SetDraft(TemplateDraft):
    item: int = Field(description="The item number of the request this draft answers")


class TemplateSetDrafts(BaseModel):
    drafts: list[SetDraft]


SET_SIZE = 12  # templates asked for in one call: six reasons, a text and an email each

SET_RULE = """
This time the JSON holds several templates to write, in "requests". Each one has an "item" number and its own fields, and the
rules above apply to each one by itself. Write "count" drafts for every item and give each draft its item number. Each
template is read on its own, so do not use the same wording for different purposes."""


TEMPLATE_SYSTEM = """You write reusable message templates for aesthetic clinics. One template is sent to many people, so
it must read well for anyone in the category described in the JSON. You know nothing about any person or clinic.
Rules:
- Personal parts are slots in curly braces. Use only the names listed in "slots", exactly as written, for example {first_name}.
  Never write a real or invented name, date, number, price, phone number, address or link.
- Start with a greeting and {first_name}: "Hi {first_name}," in English, "Bonjour {first_name}," in French.
- Always include {clinic_name}, so the reader knows who writes.
- {treatment_name} is a short singular noun such as "facial" or "soin du visage". Write "your {treatment_name}" in English and
  "votre {treatment_name}" in French, never "de {treatment_name}" or "le {treatment_name}".
- {time_since_visit} is a length of time such as "7 months" or "7 mois".
- Exactly one call to action: use {booking_link} when it is in "slots", otherwise ask the reader to reply.
- Never name a medicine or a brand, never make a medical claim, a promise of results or a guarantee.
- No offer, discount, free item or urgency. No emojis. No digits.
- Do not add an opt-out line or, in an email, a sign-off. The system adds them.
- For channel "call" write the words a staff member says on the phone, in two to four short spoken sentences: the greeting, then
  "this is {clinic_name}" ("ici {clinic_name}" in French), why they call, and one question at the end. The subject is empty.
  Never ask the person to reply or to click, and add no stage directions.
- Stay under "max_characters". For channels "sms" and "whatsapp" the subject is empty and the body is one paragraph.
  For "email" write 2 or 3 short paragraphs. Never put two slots next to each other without words between them.
- Write in the language of "language" (fr: polite "vous").
- purpose: reactivation (has not come for a while), thanks (visited days ago), reminder (next session is coming due),
  followup (next session is due, not booked yet), review (ask for an honest review, never offer a reward), package
  (sessions left on a package that will expire).
- lapse_window is the time since the last visit; visit_tier is t1 (one visit), t2 (two to four) or t3 (five or more). Let them
  shape the tone. Do not state them.
- missed_last_visit: they did not come to their last appointment. Be warm and make it easy to come back. Never blame, and do not
  say that they missed it.
- Write "count" drafts that differ in angle and wording, not only in a few words."""
