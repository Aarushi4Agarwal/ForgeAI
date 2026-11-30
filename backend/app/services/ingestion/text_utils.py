"""Text decoding and normalisation shared by all parsers."""

import re

_ENCODINGS = ("utf-8-sig", "cp1252")
_MULTI_BLANK_LINES = re.compile(r"\n{3,}")
_TRAILING_SPACE = re.compile(r"[ \t]+\n")
_INLINE_WHITESPACE = re.compile(r"[ \t ]{2,}")


def decode_text(data: bytes) -> tuple[str, str]:
    """Decode bytes, preferring UTF-8 (with or without BOM), else Windows-1252.

    Returns (text, encoding). Windows-1252 is the realistic fallback for
    documents exported from Office tools on Windows.
    """
    for encoding in _ENCODINGS:
        try:
            return data.decode(encoding), encoding
        except UnicodeDecodeError:
            continue
    raise UnicodeDecodeError("unknown", data, 0, len(data), "not UTF-8 or Windows-1252 text")


# Typographic ligatures (U+FB00-FB06). PDF text layers often keep them, so "staff"
# would be extracted as "staﬀ": invisible to readers but a different word to the
# embedding model and to exact fact matching. Found with a PyMuPDF-generated demo PDF.
_LIGATURES = str.maketrans({"ﬀ": "ff", "ﬁ": "fi", "ﬂ": "fl", "ﬃ": "ffi", "ﬄ": "ffl",
                            "ﬅ": "st", "ﬆ": "st"})


def normalize_text(text: str) -> str:
    """Unify newlines, expand ligatures, collapse runs of spaces and blank lines, strip edges."""
    text = text.replace("\r\n", "\n").replace("\r", "\n").replace("\x00", "").translate(_LIGATURES)
    text = _INLINE_WHITESPACE.sub(" ", text)
    text = _TRAILING_SPACE.sub("\n", text)
    text = _MULTI_BLANK_LINES.sub("\n\n", text)
    return text.strip()


def looks_like_text(data: bytes, sample_size: int = 4096) -> bool:
    """Binary files almost always contain NUL bytes early on; text never does."""
    return b"\x00" not in data[:sample_size]
