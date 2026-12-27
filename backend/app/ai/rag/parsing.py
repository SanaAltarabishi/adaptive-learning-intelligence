"""parsing (merged module).
"""
import logging
import re
import unicodedata
from app.ai.rag.models import (ContentType, Element)
from app.core.errors import (IngestionError)
from html.parser import (HTMLParser)
from pathlib import (Path)
from typing import (Any, Protocol)


# ==================== base ====================
class DocumentParser(Protocol):
    def supports(self, path: Path) -> bool: ...
    def parse(self, path: Path) -> list[Element]: ...
# normalizer:(Global Variables):
_WS = re.compile(r"[ \t]+")
_BLANKS = re.compile(r"\n{3,}")

# Standalone Functions:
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
# ==================== plain_parser ====================
_FENCE = re.compile(r"^```(\w*)\s*$")
_HEADING = re.compile(r"^(#{1,6})\s+(.*)$")

class PlainTextParser:
    """TXT and Markdown without heavy dependencies; understands headings and fenced code."""

    def supports(self, path: Path) -> bool:
        return path.suffix.lower() in {".txt", ".md"}

    def parse(self, path: Path) -> list[Element]:
        return parse_markdown(path.read_text(encoding="utf-8", errors="replace"))
# ========================================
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
# ==================== html_parser ====================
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
_HTML_HEADING = re.compile(r"^h([1-6])$")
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

        heading = _HTML_HEADING.match(tag)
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

        heading = _HTML_HEADING.match(tag)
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


# ==================== docling_parser ====================
log = logging.getLogger(__name__)

SUPPORTED = {".pdf", ".docx", ".pptx", ".html", ".htm", ".md", ".png", ".jpg", ".jpeg", ".xlsx"}
_HEADING_LABELS = {"title", "section_header"}
_SKIP_LABELS = {"page_header", "page_footer"}


def _item_label(item: Any) -> str:
    return str(
        getattr(getattr(item, "label", None), "value", getattr(item, "label", ""))
    )


def _item_location(
    item: Any, fallback_page: int | None = None
) -> tuple[int | None, dict[str, Any] | None]:
    provenance = getattr(item, "prov", None) or []
    if not provenance:
        return fallback_page, None

    provenance_item = provenance[0]
    page = getattr(provenance_item, "page_no", fallback_page)
    bbox = getattr(provenance_item, "bbox", None)
    if bbox is None:
        return page, None

    if isinstance(bbox, dict):
        data = dict(bbox)
    else:
        data = {}
        for key in ("l", "t", "r", "b", "x0", "y0", "x1", "y1", "coord_origin"):
            value = getattr(bbox, key, None)
            if hasattr(value, "value"):
                value = value.value
            if value is not None and isinstance(value, (str, int, float, bool)):
                data[key] = value
    return page, data or None


def _resolve_child(child: Any, doc: Any) -> Any:
    resolver = getattr(child, "resolve", None)
    return resolver(doc) if callable(resolver) else child


def _child_content(item: Any, label: str, doc: Any) -> tuple[ContentType, str] | None:
    text = (item if isinstance(item, str) else getattr(item, "text", "") or "").strip()
    if label == "table":
        exporter = getattr(item, "export_to_markdown", None)
        if callable(exporter):
            text = exporter(doc=doc).strip()
        return (ContentType.TABLE, text) if text else None
    if label == "code":
        return (ContentType.CODE, normalize_code(text)) if text else None
    if label == "formula":
        return (ContentType.EQUATION, text) if text else None
    if label == "picture":
        return None
    return (ContentType.TEXT, normalize_text(text)) if text else None


class DoclingParser:
    """Layout-aware parsing (incl. tables, formulas, OCR) via Docling."""

    def __init__(self) -> None:
        self._converter = None

    def supports(self, path: Path) -> bool:
        return path.suffix.lower() in SUPPORTED

    def _get_converter(self):
        if self._converter is None:
            from docling.document_converter import DocumentConverter
            self._converter = DocumentConverter()
        return self._converter

    def warm_up(self) -> None:
        """Load the layout/table models now instead of during the first upload (~10 s)."""
        try:
            from docling.datamodel.base_models import InputFormat
            self._get_converter().initialize_pipeline(InputFormat.PDF)
        except Exception:  # noqa: BLE001 - optional optimisation: models then load on first use
            log.warning("Docling warm-up failed; models will load on the first upload", exc_info=True)

    def parse(self, path: Path) -> list[Element]:
        try:
            doc = self._get_converter().convert(str(path)).document
        except Exception as exc:
            log.exception("Docling failed for %s", path.name)
            raise IngestionError(f"Could not parse {path.name}") from exc

        document_items = list(doc.iterate_items())
        picture_children: dict[int, list[tuple[int, Any]]] = {}
        picture_child_ids: set[int] = set()
        seen_captions: set[str] = set()

        for parent, _ in document_items:
            if _item_label(parent) != "picture":
                continue
            # Mark both children and referenced captions so captions are never emitted twice
            for cap_ref in getattr(parent, "captions", None) or []:
                try:
                    cap_item = _resolve_child(cap_ref, doc)
                    picture_child_ids.add(id(cap_item))
                except Exception:
                    log.debug("Could not resolve Docling picture caption ref", exc_info=True)
            children = []
            for child_index, child_ref in enumerate(
                getattr(parent, "children", None) or [], start=1
            ):
                try:
                    child = _resolve_child(child_ref, doc)
                except Exception:
                    log.warning(
                        "Could not resolve Docling picture child %d from %s",
                        child_index,
                        path.name,
                        exc_info=True,
                    )
                    continue
                children.append((child_index, child))
                if _item_label(child) != "picture":
                    picture_child_ids.add(id(child))
            picture_children[id(parent)] = children

        elements: list[Element] = []
        headings: list[str] = []
        picture_index = 0
        for item, level in document_items:
            label = _item_label(item)
            if label in _SKIP_LABELS:
                continue
            if label != "picture" and id(item) in picture_child_ids:
                continue
            page, bbox = _item_location(item)
            text = (getattr(item, "text", "") or "").strip()

            if label in _HEADING_LABELS and text:
                depth = (
                    max(0, int(getattr(item, "level", level or 1)) - 1)
                    if label == "section_header"
                    else 0
                )
                headings = headings[:depth] + [text]
                continue
            path_ = tuple(headings)
            metadata = {"bbox": bbox} if bbox else {}
            if label == "table":
                md = item.export_to_markdown(doc=doc)
                if md.strip():
                    elements.append(Element(ContentType.TABLE, md.strip(), path_, page, metadata))
            elif label == "code" and text:
                elements.append(
                    Element(ContentType.CODE, normalize_code(text), path_, page, metadata)
                )
            elif label == "formula" and text:
                elements.append(Element(ContentType.EQUATION, text, path_, page, metadata))
            elif label == "picture":
                picture_index += 1
                picture_id = f"picture-{picture_index}"
                caption = ""
                try:
                    caption = item.caption_text(doc) or ""
                except Exception:
                    log.warning(
                        "Could not extract Docling picture caption from %s",
                        path.name,
                        exc_info=True,
                    )
                picture_metadata = {
                    **metadata,
                    "picture_id": picture_id,
                    "docling_label": label,
                }
                norm_cap = normalize_text(caption) if caption.strip() else ""
                if norm_cap and norm_cap not in seen_captions:
                    seen_captions.add(norm_cap)
                    elements.append(
                        Element(
                            ContentType.IMAGE,
                            norm_cap,
                            path_,
                            page,
                            picture_metadata,
                        )
                    )
                for child_index, child in picture_children.get(id(item), []):
                    try:
                        child_label = _item_label(child)
                        child_value = _child_content(child, child_label, doc)
                    except Exception:
                        log.warning(
                            "Could not extract Docling picture child %d from %s",
                            child_index,
                            path.name,
                            exc_info=True,
                        )
                        continue
                    if child_value is None:
                        continue
                    child_type, child_text = child_value
                    if child_label == "caption" and child_text in seen_captions:
                        continue
                    child_page, child_bbox = _item_location(child, page)
                    child_metadata = {
                        "parent_picture_id": picture_id,
                        "parent_picture_page": page,
                        "parent_picture_bbox": bbox,
                        "docling_label": child_label,
                    }
                    if child_bbox:
                        child_metadata["bbox"] = child_bbox
                    elements.append(
                        Element(
                            child_type,
                            child_text,
                            path_,
                            child_page,
                            child_metadata,
                        )
                    )
            elif label == "caption":
                norm_cap = normalize_text(text)
                if norm_cap and norm_cap not in seen_captions:
                    seen_captions.add(norm_cap)
                    elements.append(Element(ContentType.TEXT, norm_cap, path_, page, metadata))
            elif text:
                elements.append(
                    Element(ContentType.TEXT, normalize_text(text), path_, page, metadata)
                )
        return elements


# ==================== registry ====================
class ParserRegistry:
    """First parser that supports the file wins. Register new formats here (Open/Closed)."""

    def __init__(self, parsers: list[DocumentParser] | None = None) -> None:
        self._parsers = parsers or [
            PlainTextParser(),
            HTMLDocumentParser(),
            DoclingParser(),
        ]

    def warm_up(self) -> None:
        for p in self._parsers:
            warm = getattr(p, "warm_up", None)
            if callable(warm):
                warm()

    def parse(self, path: Path) -> list[Element]:
        for p in self._parsers:
            if p.supports(path):
                return p.parse(path)
        raise IngestionError(f"Unsupported file type: {path.suffix}")
