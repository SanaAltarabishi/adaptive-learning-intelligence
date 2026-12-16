from app.ai.rag.chunking.router import ChunkRouter
from app.ai.rag.context import assemble_context
from app.ai.rag.evaluation.metrics import hit_rate_at_k, mrr
from app.ai.rag.models import ContentType, Element, RetrievedChunk
from app.ai.rag.parsing.plain_parser import parse_markdown

MD = """# Intro
## Loops
A for loop iterates over a sequence.

```python
for i in range(3):
    print(i)
```

Another paragraph.
"""


def test_markdown_structure_and_code():
    els = parse_markdown(MD)
    types = [e.type for e in els]
    assert types == [ContentType.TEXT, ContentType.CODE, ContentType.TEXT]
    assert els[0].heading_path == ("Intro", "Loops")
    assert els[1].metadata["language"] == "python"
    assert "    print(i)" in els[1].content


def test_sibling_headings_do_not_inherit_previous_heading_with_bom():
    els = parse_markdown(
        "\ufeff# Python Basics\n\n"
        "## Variables\nVariable details.\n\n"
        "## Loops\nLoop details.\n\n"
        "## Functions\nFunction details."
    )
    paths_by_content = {element.content: element.heading_path for element in els}

    assert paths_by_content["Variable details."] == ("Python Basics", "Variables")
    assert paths_by_content["Loop details."] == ("Python Basics", "Loops")
    assert paths_by_content["Function details."] == ("Python Basics", "Functions")


def test_nested_heading_paths_are_preserved():
    els = parse_markdown(
        "# Python Basics\n\n"
        "## Loops\n\n"
        "### For loops\nFor-loop details.\n\n"
        "### While loops\nWhile-loop details.\n\n"
        "## Functions\nFunction details."
    )
    paths_by_content = {element.content: element.heading_path for element in els}

    assert paths_by_content["For-loop details."] == (
        "Python Basics",
        "Loops",
        "For loops",
    )
    assert paths_by_content["While-loop details."] == (
        "Python Basics",
        "Loops",
        "While loops",
    )
    assert paths_by_content["Function details."] == (
        "Python Basics",
        "Functions",
    )


def test_router_keeps_code_whole_and_splits_long_text():
    r = ChunkRouter(max_chars=300, overlap=30)
    long_text = " ".join(f"Sentence number {i} is here." for i in range(60))
    chunks = r.chunk([Element(ContentType.TEXT, long_text, ("A",)),
                      Element(ContentType.CODE, "x = 1\nprint(x)", ("A",))])
    assert sum(c.type == ContentType.CODE for c in chunks) == 1
    texts = [c for c in chunks if c.type == ContentType.TEXT]
    assert len(texts) > 1 and all(len(c.content) <= 400 for c in texts)


def test_table_split_repeats_header():
    rows = "\n".join(f"| {i} | v{i} |" for i in range(80))
    table = "| id | val |\n|---|---|\n" + rows
    chunks = ChunkRouter(max_chars=300).chunk([Element(ContentType.TABLE, table)])
    assert len(chunks) > 1
    assert all(c.content.startswith("| id | val |") for c in chunks)


def _rc(i, text):
    return RetrievedChunk(str(i), "d", text, "text", ["H"], 1, 0.1)


def test_context_dedup_and_budget():
    ctx, src = assemble_context([_rc(1, "alpha"), _rc(2, "alpha"), _rc(3, "beta" * 10)], 1000)
    assert [s.index for s in src] == [1, 2] and "[2]" in ctx
    ctx, src = assemble_context([_rc(1, "a" * 50), _rc(2, "b" * 50)], 60)
    assert len(src) == 1


def test_metrics():
    res = [["a", "b"], ["x", "y"]]
    rel = [{"b"}, {"z"}]
    assert hit_rate_at_k(res, rel, 2) == 0.5
    assert mrr(res, rel) == 0.25


