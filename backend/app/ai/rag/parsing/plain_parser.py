import re
from pathlib import Path

from app.ai.rag.models import ContentType, Element
from app.ai.rag.parsing.normalizer import normalize_code, normalize_text

_FENCE = re.compile(r"^```(\w*)\s*$")
_HEADING = re.compile(r"^(#{1,6})\s+(.*)$")


class PlainTextParser:
    """TXT and Markdown without heavy dependencies; understands headings and fenced code."""

    def supports(self, path: Path) -> bool:
        return path.suffix.lower() in {".txt", ".md"}

    def parse(self, path: Path) -> list[Element]:
        return parse_markdown(path.read_text(encoding="utf-8", errors="replace"))


def parse_markdown(text: str) -> list[Element]:
    text = text.removeprefix("\ufeff")

    elements: list[Element] = []
    headings: list[str] = []
    para: list[str] = []
    code: list[str] | None = None
    lang = ""

    def flush() -> None:
        if para:
            body = normalize_text("\n".join(para))
            if body:
                elements.append(Element(ContentType.TEXT, body, tuple(headings)))
            para.clear()

    for line in text.splitlines():
        fence = _FENCE.match(line.strip())
        if code is not None:
            if fence:
                body = normalize_code("\n".join(code))
                if body:
                    elements.append(Element(ContentType.CODE, body, tuple(headings),
                                            metadata={"language": lang}))
                code = None
            else:
                code.append(line)
            continue
        if fence:
            flush(); code, lang = [], fence.group(1)
            continue
        m = _HEADING.match(line)
        if m:
            flush()
            level = len(m.group(1))
            headings = headings[:level - 1]
            headings.append(m.group(2).strip())
        elif not line.strip():
            flush()
        else:
            para.append(line)
    flush()
    return elements
# what we are doing here ?

