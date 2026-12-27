"""ingestion (merged module)."""

import asyncio
import logging
from app.ai.rag.chunking import ChunkRouter
from app.ai.rag.embeddings import Embedder
from app.ai.rag.models import Chunk, Element
from app.ai.rag.parsing import ParserRegistry
from app.ai.rag.retrieval import ChunkStore, content_hash
from app.core.errors import IngestionError
from dataclasses import dataclass
from pathlib import Path
from time import perf_counter

# pipeline:
log = logging.getLogger(__name__)


@dataclass
class IngestResult:
    document_id: str
    chunks: int
    duplicate: bool


class IngestionPipeline:
    """parse -> normalize (in parser) -> content-type chunking -> embed -> store (transactional)."""

    def __init__(
        self,
        parsers: ParserRegistry,
        chunker: ChunkRouter,
        embedder: Embedder,
        store: ChunkStore,
        *,
        debug_enabled: bool = False,
    ) -> None:
        self._parsers, self._chunker, self._embedder, self._store = (
            parsers,
            chunker,
            embedder,
            store,
        )
        self._debug_enabled = debug_enabled
        self._debug_output_failed = False

    def warm_up(self) -> None:
        self._parsers.warm_up()

    def _debug_print(self, *values: object) -> None:
        if not self._debug_enabled or self._debug_output_failed:
            return
        try:
            print(*values, flush=True)
        except (
            Exception
        ):  # noqa: BLE001 - console diagnostics must not affect ingestion
            self._debug_failure()

    def _debug_failure(self) -> None:
        self._debug_output_failed = True
        try:
            log.exception("RAG ingestion debug output failed; disabling console output")
        except Exception:  # noqa: BLE001 - a failing logger must not affect ingestion
            self._debug_output_failed = True

    def _debug_run(self, callback, *args: object) -> None:
        if not self._debug_enabled or self._debug_output_failed:
            return
        try:
            callback(*args)
        except Exception:  # noqa: BLE001 - debug formatting must not affect ingestion
            self._debug_failure()

    def _debug_stage(self, name: str, document_id: str, elapsed: float) -> None:
        if not self._debug_enabled or self._debug_output_failed:
            return
        self._debug_print(f"\n========== RAG INGESTION: {name} ==========")
        self._debug_print(f"document_id={document_id} elapsed_ms={elapsed * 1000:.2f}")
# ------------ start of debug_elements
    def _debug_elements(
        self, elements: list[Element], document_id: str, elapsed: float
    ) -> None:
        if not self._debug_enabled or self._debug_output_failed:
            return
        self._debug_stage("Parsing", document_id, elapsed)
        self._debug_print(
            f"Parser returned {len(elements)} elements; normalization is performed "
            "inside the parser."
        )
        self._debug_stage("Cleaning / normalization", document_id, elapsed)
        self._debug_print(
            "These are the parser's normalized Element outputs "
            "(normalization is included in parsing time)."
        )
        for index, element in enumerate(elements, start=1):
            if self._debug_output_failed:
                return
            self._debug_print(
                f"[element {index}/{len(elements)}] type={element.type.value} "
                f"page={element.page!r} heading_path={element.heading_path!r} "
                f"metadata={element.metadata!r}"
            )
            self._debug_print(element.content)
# ------------ end of debug_elements
    def _debug_chunks(
        self, chunks: list[Chunk], document_id: str, elapsed: float
    ) -> None:
        if not self._debug_enabled or self._debug_output_failed:
            return
        self._debug_stage("Chunking", document_id, elapsed)
        self._debug_print(f"Produced {len(chunks)} chunks.")
        for index, chunk in enumerate(chunks, start=1):
            if self._debug_output_failed:
                return
            self._debug_print(
                f"[chunk {index}/{len(chunks)}] chunk_index={index - 1} "
                f"type={chunk.type.value} page={chunk.page!r} "
                f"heading_path={chunk.heading_path!r} metadata={chunk.metadata!r}"
            )
            self._debug_print(chunk.content)

    def _debug_embeddings(
        self, embeddings: list[list[float]], document_id: str, elapsed: float
    ) -> None:
        if not self._debug_enabled or self._debug_output_failed:
            return
        self._debug_stage("Embedding", document_id, elapsed)
        dimensions = sorted({len(vector) for vector in embeddings})
        self._debug_print(
            f"Vector count={len(embeddings)} dimensions={dimensions}; values omitted."
        )
        for index, vector in enumerate(embeddings, start=1):
            if self._debug_output_failed:
                return
            self._debug_print(
                f"[embedding {index}/{len(embeddings)}] dimensions={len(vector)}"
            )

    def _debug_storage(
        self, document_id: str, chunks: list[Chunk], elapsed: float
    ) -> None:
        if not self._debug_enabled or self._debug_output_failed:
            return
        self._debug_stage("Storage", document_id, elapsed)
        self._debug_print(
            f"Store completed; document_id={document_id} chunks_reported={len(chunks)}."
        )
        for index in range(len(chunks)):
            if self._debug_output_failed:
                return
            self._debug_print(
                f"[storage item {index + 1}/{len(chunks)}] "
                f"chunk_index={index} submitted."
            )

    def ingest_file(
        self,
        path: Path,
        course_id: str,
        title: str | None = None,
        source_uri: str | None = None,
    ) -> IngestResult:
        stage_started = perf_counter()
        # a) SHA-256 hash
        digest = content_hash(path.read_bytes())
        # b) duplicate check
        existing = self._store.find_document(course_id, digest)
        loading_elapsed = perf_counter() - stage_started
        document_id = existing or "pending (assigned during storage)"
        self._debug_run(
            self._debug_stage,
            "Document loading",
            existing or f"pending:{digest[:12]}",
            loading_elapsed,
        )
        self._debug_run(
            self._debug_print,
            f"file={path.name!r} sha256={digest} duplicate={existing is not None}",
        )
        if existing:
            self._debug_run(
                self._debug_print,
                "Duplicate detected; parsing, normalization, chunking, embedding, "
                "and storage were skipped.",
            )
            return IngestResult(existing, 0, True)

        stage_started = perf_counter()
        # c) parse :
        # → ParserRegistry: PlainText → HTML → Docling
        # → returns List[Element] (TEXT, CODE, TABLE, IMAGE, EQUATION)
        elements = self._parsers.parse(path)
        parsing_elapsed = perf_counter() - stage_started
        self._debug_run(self._debug_elements, elements, document_id, parsing_elapsed)

        stage_started = perf_counter()
        # d) Chunk
        chunks = self._chunker.chunk(elements)
        # → ChunkRouter: chunk by content type
        # → TEXT: quality-based splitting (3 strategies, pick best)
        # → CODE: split at blank lines
        # → TABLE: split by rows, repeat header
        # → IMAGE/EQUATION: atomic (no split)
        chunking_elapsed = perf_counter() - stage_started
        self._debug_run(self._debug_chunks, chunks, document_id, chunking_elapsed)
        if not chunks:
            raise IngestionError("No extractable content found in the document")

        stage_started = perf_counter()

        # e) embed :
        # → E5 model, 384 dims, "passage: " prefix
        embeddings = self._embedder.embed_passages([c.content for c in chunks])
        embedding_elapsed = perf_counter() - stage_started
        self._debug_run(
            self._debug_embeddings, embeddings, document_id, embedding_elapsed
        )

        stage_started = perf_counter()
        # f) Store (single transaction)
        doc_id = self._store.save_document(
            course_id,
            title or path.stem,
            source_uri if source_uri is not None else path.name,
            digest,
            chunks,
            embeddings,
        )
        storage_elapsed = perf_counter() - stage_started
        self._debug_run(self._debug_storage, doc_id, chunks, storage_elapsed)
        # → INSERT documents + document_chunks + embeddings
        # → all or nothing
        return IngestResult(doc_id, len(chunks), False)

    async def ingest_file_async(
        self,
        path: Path,
        course_id: str,
        title: str | None = None,
        source_uri: str | None = None,
    ):
        return await asyncio.to_thread(
            self.ingest_file, path, course_id, title, source_uri
        )
