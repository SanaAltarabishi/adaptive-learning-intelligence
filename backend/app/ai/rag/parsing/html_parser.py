import re
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

from app.ai.rag.models import ContentType, Element
from app.ai.rag.parsing.normalizer import normalize_code, normalize_text

_BLOCK_TAGS = {
    "address",
    "article",
    "aside",
    "blockquote",
    "div",
    "footer",
    "header",
    "main",
    "nav",
    "p",
    "section",
}
_HEADING = re.compile(r"^h([1-6])$")
_LANGUAGE = re.compile(r"(?:language|lang)-([\w+-]+)")
_SKIP_TAGS = {"aside", "footer", "form", "header", "nav"}
_SKIP_CLASS_MARKERS = ("sidebar", "related", "toc", "breadcrumb")


def _should_skip_element(tag: str, attributes: dict[str, str]) -> bool:
    if tag in _SKIP_TAGS:
        return True
    if attributes.get("role", "").casefold() == "navigation":
        return True
    classes = attributes.get("class", "").casefold().split()
    return any(
        token == marker
        or token.startswith(marker)
        or token.endswith(marker)
        or f"-{marker}-" in token
        or f"_{marker}_" in token
        for token in classes
        for marker in _SKIP_CLASS_MARKERS
    )


class _HTMLToElements(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.elements: list[Element] = []
        self.headings: list[str] = []
        self.current_anchor: str = ""
        self.text_parts: list[str] = []
        self.text_links: list[dict[str, str]] = []
        self.anchor_href: str | None = None
        self.anchor_parts: list[str] = []
        self.heading_parts: list[str] | None = None
        self.heading_id: str = ""
        self.pre_parts: list[str] | None = None
        self.pre_language = ""
        self.skip_stack: list[str] = []
        self.list_stack: list[tuple[str, int]] = []
        self.table_rows: list[list[str]] | None = None
        self.table_row: list[str] | None = None
        self.table_cell: list[str] | None = None

    def _base_metadata(self) -> dict[str, Any]:
        return {"anchor": self.current_anchor} if self.current_anchor else {}

    def _flush_text(self) -> None:
        text = normalize_text("".join(self.text_parts))
        if text:
            metadata = self._base_metadata()
            if self.text_links:
                metadata["links"] = list(self.text_links)
            self.elements.append(
                Element(ContentType.TEXT, text, tuple(self.headings), metadata=metadata)
            )
        self.text_parts.clear()
        self.text_links.clear()

    def _append_data(self, data: str) -> None:
        if self.skip_stack:
            return
        if self.pre_parts is not None:
            self.pre_parts.append(data)
        elif self.table_cell is not None:
            self.table_cell.append(data)
        elif self.heading_parts is not None:
            self.heading_parts.append(data)
        else:
            self.text_parts.append(data)
        if self.anchor_href is not None:
            self.anchor_parts.append(data)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attributes = {key: value or "" for key, value in attrs}
        if self.skip_stack:
            if tag in {"script", "style", "noscript"} or _should_skip_element(
                tag, attributes
            ):
                self.skip_stack.append(tag)
            return
        if tag in {"script", "style", "noscript"} or _should_skip_element(
            tag, attributes
        ):
            self._flush_text()
            self.skip_stack.append(tag)
            return

        if tag == "section" and attributes.get("id"):
            self.current_anchor = attributes["id"]

        heading = _HEADING.match(tag)
        if heading:
            self._flush_text()
            self.heading_parts = []
            self.heading_id = attributes.get("id", "")
            return

        if tag == "pre":
            self._flush_text()
            self.pre_parts = []
            language_match = _LANGUAGE.search(attributes.get("class", ""))
            self.pre_language = language_match.group(1) if language_match else ""
            return
        if tag == "code" and self.pre_parts is not None:
            language_match = _LANGUAGE.search(attributes.get("class", ""))
            if language_match:
                self.pre_language = language_match.group(1)
            return

        if tag == "table":
            self._flush_text()
            self.table_rows = []
            return
        if tag == "tr" and self.table_rows is not None:
            self.table_row = []
            return
        if tag in {"td", "th"} and self.table_row is not None:
            self.table_cell = []
            return

        if tag in {"ul", "ol"}:
            self._flush_text()
            self.list_stack.append((tag, 1))
            return
        if tag == "li":
            self._flush_text()
            if self.list_stack:
                list_type, counter = self.list_stack[-1]
                marker = f"{counter}. " if list_type == "ol" else "- "
                self.list_stack[-1] = (list_type, counter + 1)
                self.text_parts.append("> " * (len(self.list_stack) - 1) + marker)
            return

        if tag == "a":
            if (
                self.heading_parts is None
                and self.pre_parts is None
                and self.table_cell is None
            ):
                self.anchor_href = attributes.get("href") or None
                self.anchor_parts = []
            return
        if tag == "br":
            if self.pre_parts is not None:
                self.pre_parts.append("\n")
            elif self.table_cell is not None:
                self.table_cell.append("\n")
            elif self.heading_parts is not None:
                self.heading_parts.append("\n")
            else:
                self.text_parts.append("\n")
            return
        if tag == "img":
            alt = normalize_text(attributes.get("alt", ""))
            meta = {
                **self._base_metadata(),
                **{
                    key: value
                    for key, value in (
                        ("alt", attributes.get("alt")),
                        ("src", attributes.get("src")),
                        ("title", attributes.get("title")),
                    )
                    if value
                },
            }
            self.elements.append(
                Element(ContentType.IMAGE, alt, tuple(self.headings), metadata=meta)
            )
            return
        if tag in _BLOCK_TAGS and not (tag == "p" and self.list_stack):
            self._flush_text()

    def handle_endtag(self, tag: str) -> None:
        if self.skip_stack:
            for index in range(len(self.skip_stack) - 1, -1, -1):
                if self.skip_stack[index] == tag:
                    del self.skip_stack[index:]
                    break
            return

        heading = _HEADING.match(tag)
        if heading and self.heading_parts is not None:
            content = normalize_text("".join(self.heading_parts))
            if content:
                level = int(heading.group(1))
                self.headings = self.headings[: level - 1]
                self.headings.append(content)
                if self.heading_id:
                    self.current_anchor = self.heading_id
            self.heading_parts = None
            self.heading_id = ""
            return

        if tag == "pre" and self.pre_parts is not None:
            content = normalize_code("".join(self.pre_parts))
            if content:
                metadata = self._base_metadata()
                if self.pre_language:
                    metadata["language"] = self.pre_language
                self.elements.append(
                    Element(
                        ContentType.CODE,
                        content,
                        tuple(self.headings),
                        metadata=metadata,
                    )
                )
            self.pre_parts = None
            self.pre_language = ""
            return

        if tag in {"td", "th"} and self.table_cell is not None:
            self.table_row.append(normalize_text("".join(self.table_cell)))
            self.table_cell = None
            return
        if tag == "tr" and self.table_row is not None:
            self.table_rows.append(self.table_row)
            self.table_row = None
            return
        if tag == "table" and self.table_rows is not None:
            self._flush_table()
            self.table_rows = None
            return

        if tag == "li":
            self._flush_text()
            return
        if tag in {"ul", "ol"}:
            self._flush_text()
            if self.list_stack:
                self.list_stack.pop()
            return
        if tag == "a":
            link_text = normalize_text("".join(self.anchor_parts))
            if self.anchor_href and link_text and self.heading_parts is None:
                self.text_links.append({"text": link_text, "href": self.anchor_href})
            self.anchor_href = None
            self.anchor_parts = []
            return
        if tag in _BLOCK_TAGS and not (tag == "p" and self.list_stack):
            self._flush_text()

    def handle_data(self, data: str) -> None:
        self._append_data(data)

    def _flush_table(self) -> None:
        if not self.table_rows:
            return
        rows = [
            [cell.replace("|", r"\|") for cell in row]
            for row in self.table_rows
            if any(cell.strip() for cell in row)
        ]
        if not rows:
            return
        width = max(len(row) for row in rows)
        normalized_rows = [row + [""] * (width - len(row)) for row in rows]
        header = normalized_rows[0]
        lines = [
            "| " + " | ".join(header) + " |",
            "| " + " | ".join("---" for _ in header) + " |",
        ]
        lines.extend("| " + " | ".join(row) + " |" for row in normalized_rows[1:])
        self.elements.append(
            Element(
                ContentType.TABLE,
                "\n".join(lines),
                tuple(self.headings),
                metadata=self._base_metadata(),
            )
        )


class HTMLDocumentParser:
    """Extract semantic HTML blocks using the Python standard library."""

    def supports(self, path: Path) -> bool:
        return path.suffix.lower() in {".html", ".htm"}

    def parse(self, path: Path) -> list[Element]:
        parser = _HTMLToElements()
        parser.feed(path.read_text(encoding="utf-8", errors="replace"))
        parser.close()
        parser._flush_text()
        return parser.elements
