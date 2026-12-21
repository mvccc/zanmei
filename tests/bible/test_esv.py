import json

import pytest

from bible.books import esv_book_name, resolve_book
from bible.esv import EsvBible, parse_esv_html
from bible.index import parse_citations

ESV_HTML = """
<html><body>
<section data-reference="John 2">
  <p><span class="verse" data-ref="43002001"><b class="chapter-num">2 </b>Previous chapter.</span></p>
</section>
<section data-reference="John 3">
  <p><span class="verse" data-ref="43003016"><b class="verse-num">16&nbsp;</b>
    <u>Sample</u><u> </u><span class="woc"><u>text</u></span><sup class="crossref"><a>a</a></sup><u>.</u>
    <sup class="footnote"><a>1</a></sup></span></p>
  <p class="line"><span class="verse" data-ref="43003002"><b class="verse-num inline">2&nbsp;</b>
    <u>First</u><u> </u><u>line</u><u>.</u></span></p>
  <p class="line"><span class="verse" data-ref="43003002"> <u>Second</u><u> </u><u>line</u><u>.</u></span></p>
  <p><span class="verse" data-ref="43003017"><u>Next</u> <u>verse</u><u>.</u></span></p>
</section>
<section data-reference="John 4">
  <p><span class="verse" data-ref="43004001"><b class="chapter-num">4 </b>Chapter four.</span></p>
</section>
</body></html>
"""


def test_parse_esv_html():
    parsed = parse_esv_html(ESV_HTML)
    assert parsed[43][2][1] == "Previous chapter."
    assert parsed[43][3][16] == "Sample text."
    assert parsed[43][3][2] == "First line. Second line."
    assert parsed[43][3][17] == "Next verse."
    assert parsed[43][4][1] == "Chapter four."


def test_esv_search_fetches_chapter_and_reuses_context_chapters(tmp_path):
    calls = []

    def fetch(reference):
        calls.append(reference)
        return ESV_HTML

    bible = EsvBible(cache_dir=tmp_path, fetcher=fetch)
    result = bible.search(list(parse_citations("約翰福音3:16-17,2").items()))

    verses = result["約翰福音3:16-17,2"]
    assert [(verse.chapter, verse.verse) for verse in verses] == [(3, 16), (3, 17), (3, 2)]
    assert [verse.text for verse in verses] == ["Sample text.", "Next verse.", "First line. Second line."]
    assert calls == ["John 3"]

    # The John 3 page also contained John 4, which should already be cached.
    result = bible.search(list(parse_citations("John 4:1").items()))
    assert result["John4:1"][0].text == "Chapter four."
    assert calls == ["John 3"]

    cached = json.loads((tmp_path / "cache.json").read_text())
    assert cached["43"]["4"]["1"] == "Chapter four."


def test_esv_search_persists_cache(tmp_path):
    calls = 0

    def fetch(reference):
        nonlocal calls
        calls += 1
        return ESV_HTML

    EsvBible(cache_dir=tmp_path, fetcher=fetch).search(list(parse_citations("John 3:16").items()))
    assert calls == 1

    def fail_fetch(reference):
        raise AssertionError(f"cache should have covered {reference}")

    bible = EsvBible(cache_dir=tmp_path, fetcher=fail_fetch)
    verses = bible.search(list(parse_citations("John 3:16").items()))["John3:16"]
    assert verses[0].text == "Sample text."


def test_esv_missing_chapter_raises(tmp_path):
    bible = EsvBible(cache_dir=tmp_path, fetcher=lambda reference: ESV_HTML)
    with pytest.raises(LookupError):
        bible.search(list(parse_citations("John 9:1").items()))


@pytest.mark.parametrize(
    ("name", "number", "esv_name"),
    [
        ("約翰福音", 43, "John"),
        ("John", 43, "John"),
        ("1 John", 62, "1 John"),
        ("腓立比書", 50, "Philippians"),
        ("詩篇", 19, "Psalm"),
        ("Song of Solomon", 22, "Song of Solomon"),
    ],
)
def test_book_names(name, number, esv_name):
    assert resolve_book(name).number == number
    assert esv_book_name(name) == esv_name
