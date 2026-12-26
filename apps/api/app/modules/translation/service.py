"""Display translation. The app shows stored messages in the language of the screen.

Stored text never changes: what was sent stays as it was sent. A translation is made once and then kept.
"""

import hashlib
import logging
import uuid
from concurrent.futures import ThreadPoolExecutor

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.modules import ai_agent
from app.modules.translation.models import Translation

log = logging.getLogger(__name__)

MAX_TEXTS = 40  # per request
MAX_CHARS = 2000  # per text
BATCH = 6  # texts per AI call. Small calls run at the same time, so a page of cards is ready in a few seconds
WORKERS = 8


def _hash(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def _translate_chunk(chunk: list[str], lang: str) -> list[str] | None:
    try:
        return ai_agent.translate_texts(chunk, lang)
    except Exception as exc:  # AI off or a bad answer: show the originals, try again next time
        log.warning("display translation failed for %d texts: %s", len(chunk), exc)
        return None


def translate_for_display(db: Session, tenant_id: uuid.UUID, texts: list[str], lang: str = "fr") -> dict[str, str]:
    """Return {original: translation}. A text that cannot be translated is left out, so the screen shows the original."""
    wanted = list(dict.fromkeys(t for t in texts if t and t.strip()))
    hashes = {t: _hash(t) for t in wanted}
    rows = db.scalars(select(Translation).where(Translation.tenant_id == tenant_id, Translation.lang == lang,
                                                Translation.source_hash.in_(hashes.values()))).all()
    by_hash = {r.source_hash: r.text for r in rows}
    out = {t: by_hash[h] for t, h in hashes.items() if h in by_hash}
    if not ai_agent.patient_data_allowed():
        return out  # messages may name a patient, so they are not sent to the AI: the screen shows the original
    missing = [t for t in wanted if t not in out]
    chunks = [missing[i:i + BATCH] for i in range(0, len(missing), BATCH)]
    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        results = list(pool.map(_translate_chunk, chunks, [lang] * len(chunks)))
    for chunk, done in zip(chunks, results, strict=True):
        if done is None:
            continue
        for src, tr in zip(chunk, done, strict=True):
            tr = (tr or "").strip()
            if not tr:
                continue
            out[src] = tr
            db.merge(Translation(tenant_id=tenant_id, lang=lang, source_hash=hashes[src], text=tr))
    db.flush()
    return out


def clear(db: Session, tenant_id: uuid.UUID) -> None:
    """Drop the clinic's saved translations. They are copies of message text and are made again when needed."""
    db.execute(delete(Translation).where(Translation.tenant_id == tenant_id))
