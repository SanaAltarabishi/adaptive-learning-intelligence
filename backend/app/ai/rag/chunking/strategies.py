import re
from collections.abc import Callable, Iterator

from app.ai.rag.chunking.quality import ChunkQualityEvaluator
from app.ai.rag.models import Chunk, ContentType, Element

_SENTENCE = r"(?<=[.!?؟。])\s+"
_STRUCTURAL_SEPARATORS = (r"\n{2,}", r"\n+", _SENTENCE, r"\s+")
_SENTENCE_SEPARATORS = (_SENTENCE, r"\n{2,}", r"\n+", r"\s+")
_LOCATION_METADATA_KEYS = frozenset(
    {
        "bbox",
        "bboxes",
        "bounding_box",
        "boundingbox",
        "coordinates",
        "coordinate",
        "coords",
        "location",
        "position",
        "page",
        "page_index",
        "page_no",
        "page_number",
        "x",
        "y",
        "x0",
        "y0",
        "x1",
        "y1",
        "l",
        "t",
        "r",
        "b",
        "coord_origin",
    }
)


def _split_text(text: str, max_chars: int, overlap: int) -> list[str]:
    if len(text) <= max_chars:
        return [text]
    try:
        from llama_index.core.node_parser import SentenceSplitter

        splitter = SentenceSplitter(
            chunk_size=max(32, max_chars // 4),
            chunk_overlap=max(0, min(overlap, max_chars // 2) // 4),
        )
        return [chunk for chunk in splitter.split_text(text) if chunk.strip()]
    except ImportError:
        return _greedy_split(text, max_chars, overlap)


def _greedy_split(text: str, max_chars: int, overlap: int) -> list[str]:
    """Keep the former sentence-first fallback as an adaptive candidate."""
    overlap = max(0, min(overlap, max_chars // 2))
    target = max(1, max_chars - overlap)
    sentences = re.split(_SENTENCE, text)
    units: list[str] = []
    for sentence in sentences:
        if len(sentence) <= target:
            units.append(sentence)
            continue
        units.extend(_recursive_units(sentence, target, (r"\s+",)))
    chunks = _pack_units(units, target)
    return _add_overlap(chunks, max_chars, overlap)


def _split_preserving(text: str, separator: str) -> list[str]:
    parts = re.split(f"({separator})", text)
    units = []
    for index in range(0, len(parts), 2):
        unit = parts[index]
        if index + 1 < len(parts):
            unit += parts[index + 1]
        if unit:
            units.append(unit)
    return units


def _recursive_units(
    text: str, max_chars: int, separators: tuple[str, ...]
) -> list[str]:
    if len(text) <= max_chars:
        return [text]
    for index, separator in enumerate(separators):
        units = _split_preserving(text, separator)
        if len(units) > 1:
            result = []
            for unit in units:
                if len(unit) > max_chars:
                    result.extend(_recursive_units(unit, max_chars, separators[index + 1 :]))
                else:
                    result.append(unit)
            return result

    units = []
    start = 0
    while start < len(text):
        end = min(start + max_chars, len(text))
        if end < len(text):
            boundary = max(text.rfind(" ", start, end), text.rfind("\n", start, end))
            if boundary > start + max_chars // 2:
                end = boundary + 1
        units.append(text[start:end])
        start = end
    return units


def _pack_units(units: list[str], max_chars: int) -> list[str]:
    chunks: list[str] = []
    current = ""
    for unit in units:
        if current and len(current) + len(unit) > max_chars:
            chunks.append(current)
            current = unit
        else:
            current += unit
    if current:
        chunks.append(current)

    minimum = max(1, min(120, max_chars // 5))
    if (
        len(chunks) > 1
        and len(chunks[-1]) < minimum
        and len(chunks[-2]) + len(chunks[-1]) <= max_chars
    ):
        chunks[-2] += chunks.pop()
    return chunks


def _add_overlap(chunks: list[str], max_chars: int, overlap: int) -> list[str]:
    if overlap <= 0 or len(chunks) < 2:
        return chunks
    result = [chunks[0]]
    for chunk in chunks[1:]:
        previous = result[-1]
        window_start = max(0, len(previous) - overlap)
        boundary = re.search(_SENTENCE, previous[window_start:])
        if boundary is None:
            result.append(chunk)
            continue
        start = window_start + boundary.start()
        context = previous[start:]
        if len(context) + len(chunk) > max_chars:
            result.append(chunk)
            continue
        result.append(context + chunk)
    return result


def _recursive_split(
    text: str, max_chars: int, overlap: int, separators: tuple[str, ...]
) -> list[str]:
    overlap = max(0, min(overlap, max_chars // 2))
    target = max(1, max_chars - overlap)
    units = _recursive_units(text, target, separators)
    return _add_overlap(_pack_units(units, target), max_chars, overlap)


def _grouping_metadata(element: Element) -> dict:
    return {
        key: value
        for key, value in element.metadata.items()
        if key.casefold().replace("-", "_") not in _LOCATION_METADATA_KEYS
    }


def _text_groups(
    elements: list[Element], max_chars: int
) -> Iterator[list[Element]]:
    group: list[Element] = []
    group_chars = 0
    for element in elements:
        if not element.content.strip():
            continue
        matches_group = (
            group
            and element.heading_path == group[0].heading_path
            and element.page == group[0].page
            and _grouping_metadata(element) == _grouping_metadata(group[0])
            and element.metadata.get("parent_picture_id")
            == group[0].metadata.get("parent_picture_id")
            and group_chars < max_chars
        )
        if group and not matches_group:
            yield group
            group = []
            group_chars = 0
        group.append(element)
        group_chars += len(element.content)
    if group:
        yield group


def _group_metadata(group: list[Element]) -> dict:
    metadata = dict(group[0].metadata)
    if any(element.metadata.get("bbox") is not None for element in group):
        metadata["bboxes"] = [element.metadata.get("bbox") for element in group]
    return metadata


def _make_text_chunks(
    elements: list[Element],
    max_chars: int,
    overlap: int,
    split: Callable[[str, int, int], list[str]],
) -> list[Chunk]:
    chunks: list[Chunk] = []
    for group in _text_groups(elements, max_chars):
        text = "\n\n".join(element.content for element in group)
        for part in split(text, max_chars, overlap):
            if part.strip():
                chunks.append(
                    Chunk(
                        part,
                        ContentType.TEXT,
                        group[0].heading_path,
                        group[0].page,
                        _group_metadata(group),
                    )
                )
    return chunks


def _evaluate_text_candidate(
    elements: list[Element],
    max_chars: int,
    overlap: int,
    split: Callable[[str, int, int], list[str]],
    evaluator: ChunkQualityEvaluator,
) -> float:
    total = 0.0
    total_weight = 0
    for group in _text_groups(elements, max_chars):
        text = "\n\n".join(element.content for element in group)
        candidate_chunks = [
            Chunk(
                part,
                ContentType.TEXT,
                group[0].heading_path,
                group[0].page,
                _group_metadata(group),
            )
            for part in split(text, max_chars, overlap)
            if part.strip()
        ]
        quality = evaluator.evaluate(group, candidate_chunks, max_chars)
        weight = max(1, len(text))
        total += quality.score * weight
        total_weight += weight
    return total / total_weight if total_weight else 0.0


def chunk_text(
    elements: list[Element],
    max_chars: int,
    overlap: int,
    evaluator: ChunkQualityEvaluator | None = None,
) -> list[Chunk]:
    """Choose between the legacy sentence splitter and structural recursion."""
    if max_chars < 1:
        raise ValueError("max_chars must be at least 1")
    evaluator = evaluator or ChunkQualityEvaluator()
    candidates: tuple[Callable[[str, int, int], list[str]], ...] = (
        _split_text,
        lambda text, limit, amount: _recursive_split(
            text, limit, amount, _STRUCTURAL_SEPARATORS
        ),
        lambda text, limit, amount: _recursive_split(
            text, limit, amount, _SENTENCE_SEPARATORS
        ),
    )

    best_index = 0
    best_score = float("-inf")
    for index, split in enumerate(candidates):
        score = _evaluate_text_candidate(
            elements, max_chars, overlap, split, evaluator
        )
        if score > best_score:
            best_index, best_score = index, score
    return _make_text_chunks(elements, max_chars, overlap, candidates[best_index])


def chunk_code(e: Element, max_chars: int) -> list[Chunk]:
    """Keep code blocks whole; if oversized, split at blank lines then safe lines."""
    if len(e.content) <= max_chars:
        return [Chunk(e.content, e.type, e.heading_path, e.page, dict(e.metadata))]
    blocks = re.split(r"(\n\s*\n(?=\S))", e.content)
    units = []
    for index in range(0, len(blocks), 2):
        unit = blocks[index]
        if index + 1 < len(blocks):
            unit += blocks[index + 1]
        if len(unit) > max_chars:
            units.extend(_recursive_units(unit, max_chars, (r"\n+", r"\s+")))
        elif unit:
            units.append(unit)
    parts = _pack_units(units, max_chars)
    return [
        Chunk(part, e.type, e.heading_path, e.page, dict(e.metadata))
        for part in parts
    ]


def chunk_table(e: Element, max_chars: int) -> list[Chunk]:
    """Split Markdown tables by complete rows and repeat their header."""
    if len(e.content) <= max_chars:
        return [Chunk(e.content, e.type, e.heading_path, e.page, dict(e.metadata))]
    lines = e.content.splitlines()
    if len(lines) < 3 or not lines[0].lstrip().startswith("|"):
        return _chunk_atomic_text(e, max_chars)

    header = "\n".join(lines[:2])
    rows = lines[2:]
    chunks: list[str] = []
    current: list[str] = []
    current_size = len(header) + 1
    for row in rows:
        row_size = len(row) + 1
        if current and current_size + row_size > max_chars:
            chunks.append(header + "\n" + "\n".join(current))
            current = []
            current_size = len(header) + 1
        current.append(row)
        current_size += row_size
    if current:
        chunks.append(header + "\n" + "\n".join(current))
    return [
        Chunk(chunk, e.type, e.heading_path, e.page, dict(e.metadata))
        for chunk in chunks
    ]


def _chunk_atomic_text(e: Element, max_chars: int) -> list[Chunk]:
    return [
        Chunk(part, e.type, e.heading_path, e.page, dict(e.metadata))
        for part in _recursive_split(e.content, max_chars, 0, (r"\n+", r"\s+"))
    ]


def chunk_atomic(e: Element) -> list[Chunk]:
    return [Chunk(e.content, e.type, e.heading_path, e.page, dict(e.metadata))]


