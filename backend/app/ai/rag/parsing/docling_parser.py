import logging
from pathlib import Path
from typing import Any

from app.ai.rag.models import ContentType, Element
from app.ai.rag.parsing.normalizer import normalize_code, normalize_text
from app.core.errors import IngestionError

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

