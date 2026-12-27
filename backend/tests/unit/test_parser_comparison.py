from pathlib import Path

from app.ai.rag.parsing import (
    HTMLDocumentParser,
    DoclingParser,
)


def test_compare_html_and_docling_parsers():
    page = Path(__file__).parent / "page.html"

    assert page.exists(), "page.html not found"

    for parser in (HTMLDocumentParser(), DoclingParser()):
        elements = parser.parse(page)

        print(f"\n{type(parser).__name__}: {len(elements)} elements")

        for element in elements[:15]:
            print(element)

        assert elements, f"{type(parser).__name__} returned no elements"
