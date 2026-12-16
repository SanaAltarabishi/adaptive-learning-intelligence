import re
import unicodedata

_WS = re.compile(r"[ \t]+")
_BLANKS = re.compile(r"\n{3,}")


def normalize_text(text: str) -> str:
    """Unicode NFC, strip control chars, collapse whitespace. Keeps newlines and code indentation
    untouched when used via normalize_code."""
    text = unicodedata.normalize("NFC", text)
    text = "".join(ch for ch in text if ch in "\n\t" or unicodedata.category(ch)[0] != "C")
    text = _WS.sub(" ", text)
    return _BLANKS.sub("\n\n", text).strip()


def normalize_code(text: str) -> str:
    text = unicodedata.normalize("NFC", text).replace("\r\n", "\n")
    return text.strip("\n")


