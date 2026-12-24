"""Finds the catalog courses a student means by a code or part of a name."""
import re

from ..ai.privacy import normalise
from ..models import Course


def _words(text: str) -> set[str]:
    found = re.findall(r"\w+", normalise(text).lower())
    return {w[2:] if w.startswith("ال") and len(w) > 4 else w for w in found}


def match_courses(text: str, catalog: list[Course]) -> list[Course]:
    """Exact code or name first, then names that contain every word. [] = no match."""
    key = normalise(text).strip().lower()
    if not key:
        return []
    exact = [c for c in catalog if c.code.lower() == key or normalise(c.name).lower() == key]
    words = _words(text)
    return exact or [c for c in catalog if words <= _words(c.name)]
