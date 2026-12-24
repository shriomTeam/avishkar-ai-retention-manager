"""Brand module: each clinic's voice (tone, greeting, sign-off, words) and knowledge base (about, services, answers).

Its greeting and sign-off go on every message made from an approved template. The rest guides the reply agent, where that
is allowed. Safety rules stay in code: a brand voice can change how a message sounds, never what the system allows.
"""

from app.modules.brand.models import BrandProfile
from app.modules.brand.service import (
    TONES,
    BrandVoice,
    get_voice,
    greeting_line,
    greeting_word,
    save_voice,
    sign_off_line,
    style_guide,
    voice_record,
)

__all__ = ["TONES", "BrandProfile", "BrandVoice", "get_voice", "greeting_line", "greeting_word", "save_voice", "sign_off_line",
           "style_guide", "voice_record"]
