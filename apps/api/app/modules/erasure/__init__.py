"""Erasure module: anonymise a patient everywhere, keeping the figures that do not identify anyone."""

from app.modules.erasure.service import anonymise, preview

__all__ = ["anonymise", "preview"]
