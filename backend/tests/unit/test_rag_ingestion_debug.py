from pathlib import Path
from types import SimpleNamespace

from app.ai.rag.ingestion.pipeline import IngestionPipeline
from app.ai.rag.models import Chunk, ContentType, Element


class FakeParsers:
    def parse(self, path: Path) -> list[Element]:
        return [
            Element(
                ContentType.TEXT,
                "normalized element content",
                ("Heading",),
                page=1,
                metadata={"source": "test"},
            )
        ]


class FakeChunker:
    def chunk(self, elements: list[Element]) -> list[Chunk]:
        return [
            Chunk("chunk content", ContentType.TEXT, ("Heading",), page=1)
        ]


class FakeEmbedder:
    def embed_passages(self, texts: list[str]) -> list[list[float]]:
        return [[0.12345, 0.6789, 0.25] for _ in texts]


class FakeStore:
    def __init__(self):
        self.saved_source_uri = None

    def find_document(self, course_id: str, digest: str) -> None:
        return None

    def save_document(
        self, course_id, title, source_uri, digest, chunks, embeddings
    ) -> str:
        self.saved_source_uri = source_uri
        return "document-123"


def _pipeline(debug_enabled: bool) -> IngestionPipeline:
    return IngestionPipeline(
        FakeParsers(),
        FakeChunker(),
        FakeEmbedder(),
        FakeStore(),
        debug_enabled=debug_enabled,
    )


def test_debug_enabled_prints_sequential_stage_outputs_without_vector_values(
    tmp_path, capsys
):
    source = tmp_path / "source.txt"
    source.write_text("source bytes", encoding="utf-8")

    result = _pipeline(debug_enabled=True).ingest_file(source, "course-1")

    output = capsys.readouterr().out
    stages = [
        "RAG INGESTION: Document loading",
        "RAG INGESTION: Parsing",
        "RAG INGESTION: Cleaning / normalization",
        "RAG INGESTION: Chunking",
        "RAG INGESTION: Embedding",
        "RAG INGESTION: Storage",
    ]
    assert [output.index(stage) for stage in stages] == sorted(
        output.index(stage) for stage in stages
    )
    assert "normalized element content" in output
    assert "chunk content" in output
    assert "element 1/1" in output
    assert "chunk 1/1" in output
    assert "embedding 1/1" in output
    assert "Vector count=1 dimensions=[3]; values omitted." in output
    assert "0.12345" not in output
    assert "document_id=document-123" in output
    assert "elapsed_ms=" in output
    assert result.document_id == "document-123"
    assert result.chunks == 1


def test_debug_is_disabled_by_default(tmp_path, capsys):
    source = tmp_path / "source.txt"
    source.write_text("source bytes", encoding="utf-8")

    result = IngestionPipeline(
        FakeParsers(), FakeChunker(), FakeEmbedder(), FakeStore()
    ).ingest_file(source, "course-1")

    assert capsys.readouterr().out == ""
    assert result.document_id == "document-123"


def test_ingestion_uses_original_source_uri_when_provided(tmp_path):
    source = tmp_path / "upload.pdf"
    source.write_text("source bytes", encoding="utf-8")
    store = FakeStore()
    pipeline = IngestionPipeline(
        FakeParsers(), FakeChunker(), FakeEmbedder(), store
    )

    pipeline.ingest_file(source, "course-1", source_uri="original-name.pdf")

    assert store.saved_source_uri == "original-name.pdf"


def test_console_output_failure_does_not_interrupt_ingestion(
    tmp_path, monkeypatch
):
    source = tmp_path / "source.txt"
    source.write_text("source bytes", encoding="utf-8")

    def broken_print(*args, **kwargs):
        raise OSError("console unavailable")

    monkeypatch.setattr("builtins.print", broken_print)

    result = _pipeline(debug_enabled=True).ingest_file(source, "course-1")

    assert result.document_id == "document-123"
    assert result.chunks == 1


def test_pipeline_factory_uses_only_development_debug_setting(monkeypatch):
    from app.api import deps

    deps.get_pipeline.cache_clear()
    monkeypatch.setattr(deps, "get_embedder", lambda: object())
    monkeypatch.setattr(deps, "get_store", lambda: object())

    try:
        for app_env, debug_enabled, expected in (
            ("development", True, True),
            ("development", False, False),
            ("production", True, False),
        ):
            deps.get_pipeline.cache_clear()
            monkeypatch.setattr(
                deps,
                "get_settings",
                lambda app_env=app_env, debug_enabled=debug_enabled: SimpleNamespace(
                    app_env=app_env,
                    rag_ingestion_debug=debug_enabled,
                    chunk_max_chars=1200,
                    chunk_overlap_chars=150,
                    chunk_quality_size_weight=0.25,
                    chunk_quality_cohesion_weight=0.25,
                    chunk_quality_block_integrity_weight=0.30,
                    chunk_quality_fragmentation_weight=0.20,
                ),
            )

            assert deps.get_pipeline()._debug_enabled is expected
    finally:
        deps.get_pipeline.cache_clear()


def test_debug_off_setting_has_false_default(monkeypatch):
    from app.core.config import Settings

    monkeypatch.delenv("RAG_INGESTION_DEBUG", raising=False)
    assert Settings(_env_file=None).rag_ingestion_debug is False


