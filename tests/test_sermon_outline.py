from pathlib import Path

import pytest
from pptx import Presentation

from mvccc.slides import FLAGS, read_sermon_outline


def test_outline_preserves_order_and_uses_editable_placeholders(tmp_path):
    source = tmp_path / "outline.md"
    source.write_text("# Sermon\n\n## First\nLine one\nLine two\n\n## Second\nLast line\n")
    pages = read_sermon_outline(str(source))
    assert [(page.title, page.lines) for page in pages] == [
        ("First", ["Line one", "Line two"]),
        ("Second", ["Last line"]),
    ]
    if not FLAGS.is_parsed():
        FLAGS(["test"])
    deck = Presentation(Path(__file__).resolve().parents[1] / "mvccc_master_keynote_blue.pptx")
    for page in pages:
        page.add_to(deck)
    output = tmp_path / "outline.pptx"
    deck.save(output)
    reopened = Presentation(output)
    assert reopened.slides[-2].shapes.title.text == "First"
    assert reopened.slides[-1].shapes.title.text == "Second"
    assert any(s.is_placeholder and s.text == "Line one\nLine two" for s in reopened.slides[-2].shapes)


def test_outline_rejects_content_before_slide_heading(tmp_path):
    source = tmp_path / "outline.md"
    source.write_text("Unassigned content\n## First\nText\n")
    with pytest.raises(ValueError, match="## slide heading"):
        read_sermon_outline(str(source))
