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


def normalize_text(text: str) -> str:
    """Unify newlines, collapse runs of spaces and blank lines, strip edges."""
    text = text.replace("\r\n", "\n").replace("\r", "\n").replace("\x00", "")
    text = _INLINE_WHITESPACE.sub(" ", text)
    text = _TRAILING_SPACE.sub("\n", text)
    text = _MULTI_BLANK_LINES.sub("\n\n", text)
    return text.strip()


def looks_like_text(data: bytes, sample_size: int = 4096) -> bool:
    """Binary files almost always contain NUL bytes early on; text never does."""
    return b"\x00" not in data[:sample_size]
