"""AI agent module: every call to Gemini (Vertex AI). It cannot read patients, and patient data is refused by default."""

from app.modules.ai_agent.service import (
    ReplyAnalysis,
    ReplyDraft,
    ai_on,
    classify_reply,
    draft_reply,
    draft_template_set,
    draft_templates,
    keyword_intent,
    patient_data_allowed,
    suggest_column_mapping,
    suggest_service_intervals,
    translate_texts,
)
from app.modules.ai_agent.template_prompt import (
    SET_SIZE,
    TEMPLATE_SYSTEM,
    Category,
    Channel,
    Language,
    LapseWindow,
    Purpose,
    Slot,
    TemplateDraft,
    TemplateSpec,
    Treatment,
    VisitTier,
)

__all__ = ["SET_SIZE", "TEMPLATE_SYSTEM", "Category", "Channel", "Language", "LapseWindow", "Purpose", "ReplyAnalysis", "ReplyDraft", "Slot",
           "TemplateDraft", "TemplateSpec", "Treatment", "VisitTier",
           "ai_on", "classify_reply", "draft_reply",
           "draft_template_set", "draft_templates", "keyword_intent", "patient_data_allowed", "suggest_column_mapping",
           "suggest_service_intervals", "translate_texts"]
