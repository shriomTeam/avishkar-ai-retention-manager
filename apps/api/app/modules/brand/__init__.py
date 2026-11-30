"""Brand module: each clinic's voice (tone, greeting, sign-off, words) and knowledge base (about, services, answers).

The AI agent turns it into a style guide for every SMS, email and reply draft. Safety rules stay in code and in the
agent's own instructions, so a brand voice can change how a message sounds, never what the system allows.
"""

from app.modules.brand.models import BrandProfile
from app.modules.brand.service import (
    TONES,
    BrandVoice,
    get_voice,
    greeting_line,
    save_voice,
    sign_off_line,
    style_guide,
    voice_record,
)

__all__ = ["TONES", "BrandProfile", "BrandVoice", "get_voice", "greeting_line", "save_voice", "sign_off_line",
           "style_guide", "voice_record"]
