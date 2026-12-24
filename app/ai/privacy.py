"""Removes the student's name and university number before text leaves the server."""
import re
import unicodedata

_LETTERS = str.maketrans("أإآٱىة", "اااايه", "ـ")
HIDDEN = "[hidden]"


def normalise(text: str) -> str:
    """Make spelling variants equal: الإنذار/الانذار, مادة/ماده, ١٥/15."""
    text = unicodedata.normalize("NFKC", text).translate(_LETTERS)
    text = "".join(c for c in text if unicodedata.category(c) not in ("Mn", "Cf"))
    return "".join(str(unicodedata.digit(c)) if c.isdigit() else c for c in text)


def redact(text: str, name: str, number: str) -> str:
    """Return normalised text without the name, any part of it, or the number.

    It prefers hiding too much: a word that contains an Arabic name is cut too.
    """
    text = normalise(text)
    digits = re.sub(r"\W", "", normalise(number))
    if digits:
        # Also catches the number written with spaces or dashes.
        pattern = r"[\s\-_./]*".join(map(re.escape, digits))
        text = re.sub(pattern, HIDDEN, text, flags=re.IGNORECASE)
    parts = [p for p in re.split(r"[\W_]+", normalise(name)) if len(p) > 1]
    for part in sorted(parts, key=len, reverse=True):
        pattern = re.escape(part)
        if part.isascii():
            pattern = rf"(?<![a-z]){pattern}(?![a-z])"
        text = re.sub(pattern, HIDDEN, text, flags=re.IGNORECASE)
    return text
