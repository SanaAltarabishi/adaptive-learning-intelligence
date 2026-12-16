from pathlib import Path
from types import SimpleNamespace

from app.ai.rag.evaluation import chunk_stats
from app.ai.rag.evaluation.chunk_stats import collect_chunk_stats, main


def test_chunk_stats_reports_lengths_and_shares(tmp_path: Path, capsys):
    source = tmp_path / "sample.txt"
    source.write_text("alpha begins the example.", encoding="utf-8")

    stats = collect_chunk_stats(source)
    exit_code = main([str(source)])
    output = capsys.readouterr().out

    assert exit_code == 0
    assert stats["chunk_count"] == 1
    assert stats["min_length"] == len("alpha begins the example.")
    assert stats["median_length"] == len("alpha begins the example.")
    assert stats["p90_length"] == len("alpha begins the example.")
    assert stats["max_length"] == len("alpha begins the example.")
    assert stats["under_120_share"] == 1
    assert stats["lowercase_start_share"] == 1
    assert "Chunk count: 1" in output
    assert "Under 120 characters: 100.0% (1/1)" in output
    assert "Starts with a lowercase letter: 100.0% (1/1)" in output


def test_chunk_stats_uses_nearest_rank_p90_and_chunk_shares(monkeypatch, tmp_path):
    class FakeRegistry:
        def parse(self, path):
            return ["parsed"]

    class FakeRouter:
        def chunk(self, elements):
            return [
                SimpleNamespace(content="a" * 10),
                SimpleNamespace(content="B" * 100),
                SimpleNamespace(content="c" * 200),
            ]

    monkeypatch.setattr(chunk_stats, "ParserRegistry", FakeRegistry)
    monkeypatch.setattr(chunk_stats, "ChunkRouter", FakeRouter)

    stats = collect_chunk_stats(tmp_path / "not-read.txt")

    assert stats["chunk_count"] == 3
    assert stats["min_length"] == 10
    assert stats["median_length"] == 100
    assert stats["p90_length"] == 200
    assert stats["max_length"] == 200
    assert stats["under_120_share"] == 2 / 3
    assert stats["lowercase_start_share"] == 2 / 3


