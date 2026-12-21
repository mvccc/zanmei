from typing import NamedTuple


class BibleVerse(NamedTuple):
    book: str
    chapter: int
    verse: int
    text: str
