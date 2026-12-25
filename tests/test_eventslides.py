import json
from pathlib import Path

from pptx import Presentation

from mvccc.eventslides import EventDeck, group_pairs


def test_bilingual_pagination_preserves_pairs_and_splits_long_lines():
    pairs = [
        {"zh": "短句", "en": "Short line"},
        {"zh": "第二句", "en": "Second line"},
        {"zh": "第三句", "en": "A long English lyric that needs considerably more horizontal room"},
    ]
    groups = group_pairs(pairs)
    assert [pair for group in groups for pair in group] == pairs
    assert groups[0] == pairs[:2]
    assert groups[1] == pairs[2:]


def test_event_deck_keeps_program_order_language_and_verse_cues(tmp_path):
    program = {
        "template": str(Path(__file__).resolve().parents[1] / "mvccc_master_christmas.pptx"),
        "assets": str(tmp_path / "assets.json"),
        "items": [
            {"type": "section", "zh": "序樂", "en": "Prelude"},
            {"type": "song", "zh": "詩歌", "en": "Song", "asset_key": "song"},
            {"type": "song", "zh": "獻詩", "en": "Choir", "lyrics_status": "needed_exact_medley"},
        ],
    }
    Path(program["assets"]).write_text(
        json.dumps({"songs": {"song": [{"verse": "2", "pairs": [{"zh": "中文歌詞", "en": "English lyric"}]}]}})
    )
    output = tmp_path / "event.pptx"
    manifest = EventDeck(program).build(output)
    assert [page["kind"] for page in manifest] == ["cover", "section", "song_title", "lyric", "song_title"]
    deck = Presentation(output)
    texts = [shape.text for shape in deck.slides[3].shapes if shape.has_text_frame]
    assert "詩歌  ②" in texts
    assert "中文 / CHINESE" not in texts
    assert "ENGLISH / 英文" not in texts
    assert "中文歌詞" in texts
    assert "English lyric" in texts
    assert not any(slide._element.get("show") == "0" for slide in deck.slides)


def test_bilingual_markdown_keeps_repeated_choir_lines(tmp_path):
    song = tmp_path / "choir.md"
    song.write_text("# Choir\n\n## (1)\n來敬拜\nCome and worship\n來敬拜\nCome and worship\n阿們\nAmen\n")
    assets = tmp_path / "assets.json"
    assets.write_text('{"songs": {}}')
    program = {
        "template": str(Path(__file__).resolve().parents[1] / "mvccc_master_christmas.pptx"),
        "assets": str(assets),
        "items": [{"type": "song", "zh": "詩班", "en": "Choir", "language": "bilingual", "resource": str(song)}],
    }
    manifest = EventDeck(program).build(tmp_path / "choir.pptx")
    pages = [page for page in manifest if page["kind"] == "lyric"]
    assert "\n".join(page["zh"] for page in pages) == "來敬拜\n來敬拜\n阿們"
    assert "\n".join(page["en"] for page in pages) == "Come and worship\nCome and worship\nAmen"


def test_fixed_lyric_fonts_do_not_shrink_for_two_lines(tmp_path):
    from pptx.enum.text import MSO_AUTO_SIZE

    assets = tmp_path / "assets.json"
    assets.write_text('{"songs": {}}')
    event = EventDeck({"template": "mvccc_master_christmas.pptx", "assets": str(assets), "items": []})
    item = {"zh": "來屈身敬拜", "en": "Come, Let Us Worship and Bow Down"}
    slide = event.lyric(
        item, "2", 1, 1, "是祂圈中的羊\n是祂圈中的羊", "and the sheep of His hand,\njust the sheep of His hand."
    )
    for shape in slide.shapes:
        if not shape.has_text_frame:
            continue
        if "圈中的羊" in shape.text:
            assert shape.text_frame.auto_size == MSO_AUTO_SIZE.NONE
            assert shape.height.inches == 1.9
            assert {r.font.size.pt for p in shape.text_frame.paragraphs for r in p.runs} == {48}
        if "sheep of His hand" in shape.text:
            assert shape.text_frame.auto_size == MSO_AUTO_SIZE.NONE
            assert {r.font.size.pt for p in shape.text_frame.paragraphs for r in p.runs} == {36}


def test_pinyin_is_above_matching_chinese_and_cover_fonts_are_fixed(tmp_path):
    from pptx.enum.text import MSO_AUTO_SIZE

    assets = tmp_path / "assets.json"
    assets.write_text('{"songs": {}}')
    event = EventDeck({"template": "mvccc_master_christmas.pptx", "assets": str(assets), "items": []})
    item = {"zh": "有一件禮物", "en": "A Gift"}
    slide = event.lyric(item, "1", 1, 1, "有一件禮物\n你收到沒有", "Yǒu yí jiàn lǐwù\nNǐ shōudào méiyǒu", pinyin=True)
    shapes = {s.text: s for s in slide.shapes if s.has_text_frame}
    for romanized, chinese in [("Yǒu yí jiàn lǐwù", "有一件禮物"), ("Nǐ shōudào méiyǒu", "你收到沒有")]:
        assert shapes[romanized].top + shapes[romanized].height <= shapes[chinese].top
        assert shapes[chinese].text_frame.auto_size == MSO_AUTO_SIZE.NONE
    output = tmp_path / "cover.pptx"
    event = EventDeck({"template": "mvccc_master_christmas.pptx", "assets": str(assets), "items": []})
    event.build(output)
    cover = Presentation(output).slides[0]
    expected = {"山景城中國基督教會": 52, "聖誕夜崇拜": 68}
    for shape in cover.shapes:
        if shape.has_text_frame and shape.text in expected:
            assert shape.text_frame.auto_size == MSO_AUTO_SIZE.NONE
            assert {r.font.size.pt for p in shape.text_frame.paragraphs for r in p.runs} == {expected[shape.text]}


def test_maximized_lyrics_preserve_words_and_stay_inside_body(tmp_path):
    from mvccc.eventslides import text_width

    assets = tmp_path / "assets.json"
    assets.write_text('{"songs": {}}')
    event = EventDeck(
        {"template": "mvccc_master_christmas.pptx", "assets": str(assets), "items": [], "maximize_lyric_fonts": True}
    )
    item = {"zh": "詩歌", "en": "Song"}
    chinese = "是祂圈中的羊\n是祂圈中的羊"
    english = "and the sheep of His hand,\njust the sheep of His hand."
    slide = event.lyric(item, "2", 1, 1, chinese, english)
    body = [s for s in slide.shapes if s.has_text_frame and 1 < s.top.inches < 6.6]
    assert len(body) == 2
    assert body[0].text.replace("\n", "") == chinese.replace("\n", "")
    assert body[1].text.replace("\n", " ").split() == english.split()
    assert body[0].top + body[0].height < body[1].top
    for shape in body:
        size = shape.text_frame.paragraphs[0].runs[0].font.size.pt
        assert size > (48 if shape == body[0] else 36)
        assert shape.top.inches >= 1.1
        assert shape.top.inches + shape.height.inches <= 6.551
        assert all(text_width(line, size) <= shape.width.pt for line in shape.text.splitlines())


def test_font_sizes_are_consistent_across_each_song(tmp_path):
    assets = tmp_path / "assets.json"
    assets.write_text(
        json.dumps(
            {
                "songs": {
                    "song": [
                        {"verse": "1", "pairs": [{"zh": "短句", "en": "Short line"}]},
                        {
                            "verse": "2",
                            "pairs": [{"zh": "這是一段比較長的歌詞", "en": "A longer English lyric to fit consistently"}],
                        },
                    ]
                }
            }
        )
    )
    event = EventDeck(
        {
            "template": "mvccc_master_christmas.pptx",
            "assets": str(assets),
            "maximize_lyric_fonts": True,
            "consistent_song_fonts": True,
            "items": [{"type": "song", "zh": "詩歌", "en": "Song", "asset_key": "song"}],
        }
    )
    event.build(tmp_path / "consistent.pptx")
    sizes = {"F1E2AC": set(), "FFFFFF": set()}
    for page in event.manifest:
        if page["kind"] != "lyric":
            continue
        for shape in event.deck.slides[page["slide"] - 1].shapes:
            if not shape.has_text_frame or not 1 < shape.top.inches < 6.6:
                continue
            run = shape.text_frame.paragraphs[0].runs[0]
            sizes[str(run.font.color.rgb)].add(run.font.size.pt)
    assert all(len(values) == 1 for values in sizes.values())
    assert next(iter(sizes["F1E2AC"])) > 48
    assert next(iter(sizes["FFFFFF"])) > 36
