"""Look up ESV Bible text from esv.org, with a small on-disk chapter cache."""

from __future__ import annotations

import json
import logging
import re
from collections import OrderedDict, defaultdict
from collections.abc import Callable
from pathlib import Path
from urllib.parse import quote_plus

import requests
from bs4 import BeautifulSoup

from bible.books import resolve_book
from bible.index import BookCitations
from bible.types import BibleVerse

log = logging.getLogger(__name__)

DEFAULT_CACHE_DIR = Path("download/esv")
ESV_URL = "https://www.esv.org/{reference}/"
HEADERS = {"User-Agent": "zanmei-bible-lookup/0.5"}
_VERSE_REFERENCE = re.compile(r"^\d{8}$")

Fetcher = Callable[[str], str]


def parse_esv_html(html: str) -> dict[int, dict[int, dict[int, str]]]:
    """Parse an esv.org passage page into {book number: {chapter: {verse: text}}}.

    Passage pages contain several chapters for context. Verse spans carry a
    ``data-ref`` made of a two-digit book number, a three-digit chapter number
    and a three-digit verse number. Poetry may spread one verse over multiple
    spans, which are joined back together here.
    """
    soup = BeautifulSoup(html, features="lxml")
    collected: dict[int, dict[int, dict[int, list[str]]]] = defaultdict(lambda: defaultdict(lambda: defaultdict(list)))
    for span in soup.select("span.verse[data-ref]"):
        reference = span["data-ref"]
        if not _VERSE_REFERENCE.match(reference):
            continue
        # Cross references, footnote markers and verse/chapter numbers are not
        # part of the verse text.
        for tag in span.find_all("sup"):
            tag.decompose()
        for tag in span.select("b.verse-num, b.chapter-num"):
            tag.decompose()
        text = re.sub(r"\s+", " ", span.get_text("").replace("\xa0", " ")).strip()
        if not text:
            continue
        book, chapter, verse = int(reference[:2]), int(reference[2:5]), int(reference[5:])
        collected[book][chapter][verse].append(text)

    return {
        book: {
            chapter: {verse: _join_parts(parts) for verse, parts in sorted(verses.items())}
            for chapter, verses in sorted(chapters.items())
        }
        for book, chapters in sorted(collected.items())
    }


def _join_parts(parts: list[str]) -> str:
    text = ""
    for part in parts:
        if not text:
            text = part
        elif text[-1] in "([{“‘\"'" or part[0] in ',.;:!?)]}”’"':
            text += part
        else:
            text += " " + part
    return text


def fetch_esv_page(reference: str) -> str:
    """Fetch one esv.org chapter page, e.g. ``John 3``."""
    url = ESV_URL.format(reference=quote_plus(reference))
    try:
        response = requests.get(url, headers=HEADERS, timeout=30)
        response.raise_for_status()
    except requests.RequestException as exc:
        raise RuntimeError(f"failed to fetch ESV passage {reference!r} from {url}: {exc}") from exc
    return response.text


class EsvBible:
    """A Bible lookup that fetches ESV chapters on demand and caches them."""

    translation = "ESV"

    def __init__(self, cache_dir: str | Path = DEFAULT_CACHE_DIR, fetcher: Fetcher = fetch_esv_page):
        self.cache_dir = Path(cache_dir)
        self.fetcher = fetcher
        self._cache = self._load_cache()
        self._dirty = False

    @property
    def cache_path(self) -> Path:
        return self.cache_dir / "cache.json"

    def _load_cache(self) -> dict[int, dict[int, dict[int, str]]]:
        if not self.cache_path.exists():
            return {}
        try:
            raw = json.loads(self.cache_path.read_text(encoding="utf-8"))
            return {
                int(book): {
                    int(chapter): {int(verse): text for verse, text in verses.items()} for chapter, verses in chapters.items()
                }
                for book, chapters in raw.items()
            }
        except (OSError, ValueError, AttributeError) as exc:
            log.warning("ignoring unreadable ESV cache at %s: %s", self.cache_path, exc)
            return {}

    def _save_cache(self) -> None:
        if not self._dirty:
            return
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        tmp = self.cache_path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(self._cache, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        tmp.replace(self.cache_path)
        self._dirty = False

    def _chapter(self, book_number: int, book_name: str, chapter: int) -> dict[int, str]:
        chapters = self._cache.get(book_number)
        if chapters is None or chapter not in chapters:
            html = self.fetcher(f"{book_name} {chapter}")
            parsed = parse_esv_html(html)
            for number, parsed_chapters in parsed.items():
                self._cache.setdefault(number, {}).update(parsed_chapters)
            self._dirty = True
            self._save_cache()
        try:
            return self._cache[book_number][chapter]
        except KeyError as exc:
            raise LookupError(f"ESV page for {book_name} {chapter} did not contain that chapter") from exc

    def search(
        self, book_citation_list: list[tuple[str, BookCitations]], word_god: str | None = None
    ) -> dict[str, list[BibleVerse]]:
        """Search citations. ``word_god`` is accepted for parity with CUV lookups but ignored."""
        result: dict[str, list[BibleVerse]] = OrderedDict()
        for cite_str, book_citations in book_citation_list:
            input_name, citations = book_citations
            book = resolve_book(input_name)
            book_name = book.english
            verses: list[BibleVerse] = []
            for citation in citations:
                for chapter in range(citation.start.chapter, citation.end.chapter + 1):
                    chapter_verses = self._chapter(book.number, book_name, chapter)
                    start = citation.start.verse if chapter == citation.start.chapter else 1
                    end = citation.end.verse if chapter == citation.end.chapter else max(chapter_verses, default=0)
                    for verse in sorted(chapter_verses):
                        if start <= verse <= end:
                            verses.append(BibleVerse(input_name, chapter, verse, chapter_verses[verse]))
            result[cite_str] = verses
        return result
