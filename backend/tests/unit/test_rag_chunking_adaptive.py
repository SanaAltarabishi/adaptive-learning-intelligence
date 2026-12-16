from pathlib import Path
from types import SimpleNamespace

from app.ai.rag.chunking.quality import ChunkQualityEvaluator
from app.ai.rag.chunking.router import ChunkRouter
from app.ai.rag.chunking.strategies import _add_overlap
from app.ai.rag.models import Chunk, ContentType, Element
from app.ai.rag.parsing.docling_parser import DoclingParser
from app.ai.rag.parsing.html_parser import HTMLDocumentParser
from app.ai.rag.parsing.plain_parser import PlainTextParser
from app.ai.rag.parsing.registry import ParserRegistry


def test_html_parser_preserves_structure_links_code_lists_and_tables(tmp_path: Path):
    source = tmp_path / "guide.html"
    source.write_text(
        """<html><body><h1>Guide</h1><h2>Examples</h2>
        <p>Read <a href="./next.html">the next page</a>.<br>Continue here.</p>
        <ul><li>first</li><li><p>second</p><ul><li>nested</li></ul></li></ul>
        <pre><code class="language-python">def run():\n    return 1\n</code></pre>
        <table><tr><th>Name</th><th>Value</th></tr>
        <tr><td>answer</td><td>42</td></tr></table>
        <script>ignored()</script></body></html>""",
        encoding="utf-8",
    )

    elements = ParserRegistry().parse(source)
    text = [element for element in elements if element.type == ContentType.TEXT]
    code = [element for element in elements if element.type == ContentType.CODE]
    tables = [element for element in elements if element.type == ContentType.TABLE]

    assert any(element.heading_path == ("Guide", "Examples") for element in text)
    assert any("Continue here." in element.content for element in text)
    assert any(element.content == "- first" for element in text)
    assert any(element.content == "- second" for element in text)
    assert any("> - nested" in element.content for element in text)
    assert text[0].metadata["links"] == [
        {"text": "the next page", "href": "./next.html"}
    ]
    assert len(code) == 1
    assert code[0].content == "def run():\n    return 1"
    assert code[0].metadata["language"] == "python"
    assert len(tables) == 1
    assert "| Name | Value |" in tables[0].content
    assert "ignored()" not in "\n".join(element.content for element in elements)


def test_plain_parser_retains_markdown_and_text_support(tmp_path: Path):
    parser = PlainTextParser()
    markdown = tmp_path / "guide.md"
    text = tmp_path / "notes.txt"
    markdown.write_text("# Guide\n\nMarkdown content.", encoding="utf-8")
    text.write_text("Plain text content.", encoding="utf-8")

    assert parser.supports(markdown) and parser.supports(text)
    assert parser.parse(markdown)[0].heading_path == ("Guide",)
    assert parser.parse(text)[0].content == "Plain text content."


class _FakeDoclingItem:
    def __init__(self, label, text="", page=1, bbox=None, children=None):
        self.label = label
        self.text = text
        self.prov = [SimpleNamespace(page_no=page, bbox=bbox)] if bbox else []
        self.children = children or []


class _FakeTable(_FakeDoclingItem):
    def export_to_markdown(self, doc):
        return "| key | value |\n| --- | --- |\n| a | b |"


class _FakePicture(_FakeDoclingItem):
    def caption_text(self, doc):
        return "A sample diagram"


class _FakeDocument:
    def __init__(self):
        child = _FakeDoclingItem(
            "text",
            "Label inside the diagram",
            page=2,
            bbox=SimpleNamespace(l=1.0, t=2.0, r=3.0, b=4.0, coord_origin="TOPLEFT"),
        )
        self.items = [
            (_FakeDoclingItem("title", "Document title"), 1),
            (_FakeDoclingItem("text", "Explanatory paragraph"), 1),
            (_FakeDoclingItem("code", "x = 1"), 1),
            (_FakeTable("table"), 1),
            (child, 1),
            (
                _FakePicture(
                    "picture",
                    page=2,
                    bbox=SimpleNamespace(l=5.0, t=6.0, r=7.0, b=8.0, coord_origin="TOPLEFT"),
                    children=[child],
                ),
                1,
            ),
        ]

    def iterate_items(self):
        return iter(self.items)


class _FakeConverter:
    def convert(self, path):
        return SimpleNamespace(document=_FakeDocument())


def test_docling_formats_and_picture_child_relationships():
    parser = DoclingParser()
    parser._converter = _FakeConverter()
    registry = ParserRegistry([parser])

    for extension in (".pdf", ".docx", ".pptx"):
        path = Path(f"sample{extension}")
        assert parser.supports(path)
        elements = registry.parse(path)
        assert any(element.type == ContentType.CODE for element in elements)
        assert any(element.type == ContentType.TABLE for element in elements)
        picture = next(element for element in elements if element.type == ContentType.IMAGE)
        child = next(
            element for element in elements
            if element.metadata.get("parent_picture_id") == "picture-1"
        )
        assert sum(element.content == "Label inside the diagram" for element in elements) == 1
        assert picture.page == 2
        assert picture.metadata["bbox"]["l"] == 5.0
        assert child.page == 2
        assert child.metadata["bbox"]["l"] == 1.0
        assert child.metadata["parent_picture_bbox"]["r"] == 7.0


def test_router_adaptively_chunks_large_text_and_preserves_boundaries():
    source = " ".join(f"Sentence {index} explains a useful concept." for index in range(300))
    element = Element(
        ContentType.TEXT,
        source,
        ("Guide", "Details"),
        page=4,
        metadata={"source": "large-document"},
    )

    chunks = ChunkRouter(max_chars=256, overlap=24).chunk([element])

    assert len(chunks) > 1
    assert all(len(chunk.content) <= 256 for chunk in chunks)
    assert all(chunk.heading_path == ("Guide", "Details") for chunk in chunks)
    assert all(chunk.page == 4 for chunk in chunks)
    assert all(chunk.metadata == {"source": "large-document"} for chunk in chunks)
    assert element.content == source
    assert ChunkQualityEvaluator(
        {"size_compliance": 1.0, "content_cohesion": 0.0, "block_integrity": 0.0, "fragmentation": 0.0}
    ).evaluate([element], chunks, 256).size_compliance == 1.0


def test_quality_evaluator_scores_size_cohesion_integrity_and_fragmentation():
    elements = [
        Element(ContentType.TEXT, "Alpha sentence."),
        Element(ContentType.TEXT, "Beta sentence."),
    ]
    chunks = [Chunk("Alpha sentence.", ContentType.TEXT), Chunk("Beta", ContentType.TEXT)]
    quality = ChunkQualityEvaluator().evaluate(
        elements,
        chunks,
        max_chars=20,
        min_chunk_chars=5,
    )

    assert quality.size_compliance == 1.0
    assert quality.content_cohesion == 1.0
    assert quality.block_integrity == 0.5
    assert quality.tiny_chunk_rate == 0.5


def test_router_keeps_nearby_explanation_with_code_and_metadata():
    explanation = Element(
        ContentType.TEXT,
        "This example calculates the final value.",
        ("Guide", "Examples"),
        page=3,
        metadata={"source": "prose"},
    )
    code = Element(
        ContentType.CODE,
        "answer = 6 * 7",
        ("Guide", "Examples"),
        page=3,
        metadata={"language": "python"},
    )

    chunks = ChunkRouter(max_chars=100, overlap=10).chunk([explanation, code])
    code_chunk = next(chunk for chunk in chunks if chunk.type == ContentType.CODE)

    assert code_chunk.content.startswith("the final value.")
    assert "answer = 6 * 7" in code_chunk.content
    assert code_chunk.metadata["language"] == "python"
    assert code_chunk.metadata["source_content_types"] == ["text", "code"]
    assert code_chunk.metadata["associated_text_metadata"] == {"source": "prose"}
    assert any(
        chunk.type == ContentType.TEXT and chunk.content == explanation.content
        for chunk in chunks
    )


def test_html_parser_supports_html_and_htm(tmp_path: Path):
    parser = HTMLDocumentParser()
    for filename in ("page.html", "page.htm"):
        path = tmp_path / filename
        path.write_text("<h1>Title</h1><p>Content</p>", encoding="utf-8")
        assert parser.supports(path)
        assert parser.parse(path)[0].heading_path == ("Title",)


def test_text_groups_ignore_locations_and_preserve_parent_picture_boundaries():
    bbox_one = {"l": 1, "r": 2}
    bbox_two = {"l": 3, "r": 4}
    coordinates_one = {"x": 1, "y": 2}
    coordinates_two = {"x": 3, "y": 4}
    elements = [
        Element(
            ContentType.TEXT,
            "first sibling",
            ("Diagram",),
            page=2,
            metadata={
                "source": "docling",
                "bbox": bbox_one,
                "coordinates": coordinates_one,
            },
        ),
        Element(
            ContentType.TEXT,
            "second sibling",
            ("Diagram",),
            page=2,
            metadata={
                "source": "docling",
                "bbox": bbox_two,
                "coordinates": coordinates_two,
            },
        ),
        Element(
            ContentType.TEXT,
            "picture child one",
            ("Diagram",),
            page=2,
            metadata={"parent_picture_id": "picture-1", "bbox": bbox_one},
        ),
        Element(
            ContentType.TEXT,
            "picture child sibling",
            ("Diagram",),
            page=2,
            metadata={"parent_picture_id": "picture-1", "bbox": bbox_two},
        ),
        Element(
            ContentType.TEXT,
            "picture child two",
            ("Diagram",),
            page=2,
            metadata={"parent_picture_id": "picture-2", "bbox": bbox_two},
        ),
        Element(
            ContentType.TEXT,
            "different page",
            ("Diagram",),
            page=3,
            metadata={"source": "docling"},
        ),
    ]

    chunks = ChunkRouter(max_chars=500, overlap=0).chunk(elements)

    assert len(chunks) == 4
    assert chunks[0].content == "first sibling\n\nsecond sibling"
    assert chunks[0].metadata["bbox"] == bbox_one
    assert chunks[0].metadata["bboxes"] == [bbox_one, bbox_two]
    assert chunks[0].metadata["coordinates"] == coordinates_one
    assert chunks[1].metadata["parent_picture_id"] == "picture-1"
    assert chunks[1].content == "picture child one\n\npicture child sibling"
    assert chunks[1].metadata["bboxes"] == [bbox_one, bbox_two]
    assert chunks[2].metadata["parent_picture_id"] == "picture-2"
    assert chunks[3].page == 3


def test_overlap_uses_sentence_boundary_or_skips_context():
    previous = "The first sentence ends here. This second sentence continues."
    overlapped = _add_overlap([previous, "Next chunk."], max_chars=100, overlap=40)
    no_boundary = _add_overlap(
        ["A sentence without punctuation at the overlap window", "Next chunk."],
        max_chars=100,
        overlap=12,
    )

    assert overlapped[1].startswith(" This second sentence")
    assert no_boundary[1] == "Next chunk."


def test_html_parser_skips_sphinx_navigation_and_page_chrome(tmp_path: Path):
    source = tmp_path / "sphinx.html"
    source.write_text(
        """<html><body>
        <header>Header noise</header>
        <nav>Primary Navigation</nav>
        <aside>Aside noise</aside>
        <form>Form noise</form>
        <div role="navigation">Navigation role noise</div>
        <div class="sphinxsidebar">Navigation sidebar noise</div>
        <div class="related">Previous topic</div>
        <div class="toctree-wrapper">Table of contents noise</div>
        <div class="breadcrumb">Breadcrumb noise</div>
        <div class="autocorrelation">Keep autocorrelation content.</div>
        <main><h1>Python guide</h1><p>Keep this body text.</p></main>
        <footer>Footer noise</footer>
        </body></html>""",
        encoding="utf-8",
    )

    elements = HTMLDocumentParser().parse(source)
    content = "\n".join(element.content for element in elements)

    assert "Keep this body text." in content
    assert "Keep autocorrelation content." in content
    for excluded in (
        "Header noise",
        "Primary Navigation",
        "Aside noise",
        "Form noise",
        "Navigation role noise",
        "Navigation sidebar noise",
        "Previous topic",
        "Table of contents noise",
        "Breadcrumb noise",
        "Footer noise",
    ):
        assert excluded not in content


def test_registry_prefers_plain_html_and_docling_parsers_by_extension(monkeypatch):
    parser_names = []

    def fake_parse(self, path):
        parser_names.append(type(self).__name__)
        return [Element(ContentType.TEXT, type(self).__name__)]

    monkeypatch.setattr(PlainTextParser, "parse", fake_parse)
    monkeypatch.setattr(HTMLDocumentParser, "parse", fake_parse)
    monkeypatch.setattr(DoclingParser, "parse", fake_parse)
    registry = ParserRegistry()
    expected = {
        ".md": "PlainTextParser",
        ".txt": "PlainTextParser",
        ".html": "HTMLDocumentParser",
        ".htm": "HTMLDocumentParser",
        ".pdf": "DoclingParser",
        ".docx": "DoclingParser",
        ".pptx": "DoclingParser",
        ".png": "DoclingParser",
        ".jpg": "DoclingParser",
    }

    assert DoclingParser().supports(Path("also-supported.md"))
    assert DoclingParser().supports(Path("also-supported.html"))
    for suffix, parser_name in expected.items():
        elements = registry.parse(Path(f"document{suffix}"))
        assert elements[0].content == parser_name
        assert parser_names[-1] == parser_name


