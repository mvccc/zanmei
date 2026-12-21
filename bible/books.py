"""Bible book names and mappings used by the online scripture sources."""

from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

BOOK_INDEX = Path(__file__).resolve().parent.parent / "book_index.csv"


@dataclass(frozen=True)
class Book:
    number: int
    chinese: str
    chinese_abbr: str
    english: str
    english_abbr: str


def _key(name: str) -> str:
    # Citations are normally stripped of whitespace before they reach us, but
    # direct callers may pass a spaced name such as "Song of Solomon".
    return re.sub(r"[\s.]+", "", name).lower()


@lru_cache(maxsize=1)
def books() -> tuple[Book, ...]:
    rows = []
    lines = BOOK_INDEX.read_text(encoding="utf-8").splitlines()
    for line in lines[1:]:
        if not line.strip():
            continue
        chinese, chinese_abbr, english, english_abbr = (part.strip() for part in line.split("|"))
        rows.append(
            Book(
                number=len(rows) + 1,
                chinese=chinese,
                chinese_abbr=chinese_abbr,
                english=english,
                english_abbr=english_abbr,
            )
        )
    if len(rows) != 66:
        raise ValueError(f"expected 66 books in {BOOK_INDEX}, found {len(rows)}")
    return tuple(rows)


# Names used by esv.org differ from book_index.csv in a couple of places.
_ESV_NAMES = {
    "Psalms": "Psalm",
    "Song of Songs": "Song of Solomon",
}
# Alternate English names that should resolve to the same book.
_ENGLISH_ALIASES = {
    "psalm": "Psalms",
    "songofsolomon": "Song of Songs",
}
# Common names, spellings, and abbreviations that differ from book_index.csv.
_EXTRA_ALIASES = {
    "腓立比書": "腓利比書",
    "約翰一書": "約翰壹書",
    "約翰二書": "約翰貳書",
    "約翰三書": "約翰參書",
    "gen": "Genesis",
    "exod": "Exodus",
    "ex": "Exodus",
    "lev": "Leviticus",
    "num": "Numbers",
    "deut": "Deuteronomy",
    "josh": "Joshua",
    "judg": "Judges",
    "1sam": "1 Samuel",
    "2sam": "2 Samuel",
    "1kgs": "1 Kings",
    "2kgs": "2 Kings",
    "1chr": "1 Chronicles",
    "2chr": "2 Chronicles",
    "ps": "Psalms",
    "psalm": "Psalms",
    "prov": "Proverbs",
    "eccl": "Ecclesiastes",
    "song": "Song of Songs",
    "sos": "Song of Songs",
    "isa": "Isaiah",
    "jer": "Jeremiah",
    "lam": "Lamentations",
    "ezek": "Ezekiel",
    "dan": "Daniel",
    "hos": "Hosea",
    "obad": "Obadiah",
    "jonah": "Jonah",
    "mic": "Micah",
    "nah": "Nahum",
    "hab": "Habakkuk",
    "zeph": "Zephaniah",
    "hag": "Haggai",
    "zech": "Zechariah",
    "mal": "Malachi",
    "matt": "Matthew",
    "mark": "Mark",
    "luke": "Luke",
    "john": "John",
    "acts": "Acts",
    "rom": "Romans",
    "1cor": "1 Corinthians",
    "2cor": "2 Corinthians",
    "gal": "Galatians",
    "eph": "Ephesians",
    "phil": "Philippians",
    "col": "Colossians",
    "1thess": "1 Thessalonians",
    "2thess": "2 Thessalonians",
    "1tim": "1 Timothy",
    "2tim": "2 Timothy",
    "titus": "Titus",
    "philem": "Philemon",
    "heb": "Hebrews",
    "jas": "James",
    "james": "James",
    "1pet": "1 Peter",
    "2pet": "2 Peter",
    "1john": "1 John",
    "2john": "2 John",
    "3john": "3 John",
    "jude": "Jude",
    "rev": "Revelation",
}


@lru_cache(maxsize=1)
def _aliases() -> dict[str, Book]:
    by_chinese = {book.chinese: book for book in books()}
    by_english = {book.english: book for book in books()}

    aliases: dict[str, Book] = {}
    for book in books():
        aliases[_key(book.chinese)] = book
        aliases[_key(book.chinese_abbr)] = book
        aliases[_key(book.english)] = book
        aliases[_key(book.english_abbr)] = book
    for alias, target in _ENGLISH_ALIASES.items():
        aliases[_key(alias)] = by_english[target]
    for alias, target in _EXTRA_ALIASES.items():
        book = by_english.get(target) or by_chinese.get(target)
        if book:
            aliases[_key(alias)] = book
    return aliases


def resolve_book(name: str) -> Book:
    """Resolve a Chinese or English book name (full name or abbreviation)."""
    try:
        return _aliases()[_key(name)]
    except KeyError as exc:
        raise ValueError(f"unknown Bible book: {name!r}") from exc


def esv_book_name(name: str) -> str:
    """Name accepted by esv.org for the given Chinese or English book name."""
    book = resolve_book(name)
    return _ESV_NAMES.get(book.english, book.english)
