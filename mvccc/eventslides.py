"""Create an ordered, bilingual special-event deck from a program and source assets."""

from __future__ import annotations

import argparse
import json
import logging
import math
import re
from collections import Counter
from functools import lru_cache
from pathlib import Path

from PIL import ImageFont
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.text import MSO_AUTO_SIZE, MSO_VERTICAL_ANCHOR, PP_ALIGN
from pptx.util import Inches, Pt

from hymns.hymn_md import md_to_lyrics

GOLD = "F1E2AC"
WHITE = "FFFFFF"


@lru_cache(maxsize=1)
def measurement_font():
    """Measure Latin glyphs with the same font used by the exported deck."""
    arial = Path("/System/Library/Fonts/Supplemental/Arial.ttf")
    return ImageFont.truetype(str(arial) if arial.exists() else "DejaVuSans.ttf", 1000)


def text_width(text: str, size: int) -> float:
    width = 0.0
    for run in re.findall(r"[\u2e80-\uffef]+|[^\u2e80-\uffef]+", text):
        width += len(run) * size if ord(run[0]) >= 0x2E80 else measurement_font().getlength(run) * size / 1000
    return width


def visual_lines(text: str, size: int, width: float) -> list[str]:
    lines = []
    for paragraph in text.splitlines():
        tokens = list(paragraph) if re.search(r"[\u3400-\u9fff]", paragraph) else re.findall(r"\S+\s*", paragraph)
        current = ""
        for token in tokens:
            if current and text_width(current + token, size) > width:
                lines.append(current.rstrip())
                current = token.lstrip()
            else:
                current += token
        if current:
            lines.append(current.rstrip())
    return lines


def measured_height(lines: list[str], size: int) -> float:
    return len(lines) * size * 1.45 + max(0, len(lines) - 1) * 3


def estimated_rows(text: str, capacity: float) -> int:
    return max(1, math.ceil(sum(1 if ord(c) > 127 else 0.5 for c in text) / capacity))


def group_pairs(pairs: list[dict[str, str]]) -> list[list[dict[str, str]]]:
    """Keep at most four estimated lyric lines on a bilingual page."""
    groups = []
    group = []
    rows = 0
    for pair in pairs:
        count = estimated_rows(pair["zh"], 14) + estimated_rows(pair["en"], 20)
        if group and rows + count > 4:
            groups.append(group)
            group = []
            rows = 0
        group.append(pair)
        rows += count
    if group:
        groups.append(group)
    return groups


def group_lines(lines: list[str], capacity: float) -> list[list[str]]:
    groups = []
    group = []
    rows = 0
    for line in lines:
        count = estimated_rows(line, capacity)
        if group and rows + count > 4:
            groups.append(group)
            group = []
            rows = 0
        group.append(line)
        rows += count
    if group:
        groups.append(group)
    return groups


def add_text(slide, text, x, y, w, h, size, color=GOLD, bold=False, align=PP_ALIGN.CENTER, fixed_font=False):
    shape = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
    frame = shape.text_frame
    frame.clear()
    frame.word_wrap = True
    frame.auto_size = MSO_AUTO_SIZE.NONE if fixed_font else MSO_AUTO_SIZE.TEXT_TO_FIT_SHAPE
    frame.vertical_anchor = MSO_VERTICAL_ANCHOR.MIDDLE
    frame.margin_left = frame.margin_right = 0
    frame.margin_top = frame.margin_bottom = 0
    for i, line in enumerate(text.split("\n")):
        paragraph = frame.paragraphs[0] if i == 0 else frame.add_paragraph()
        paragraph.text = line
        paragraph.alignment = align
        paragraph.space_before = Pt(0)
        paragraph.space_after = Pt(3)
        paragraph.line_spacing = Pt(size * 1.25) if fixed_font else 1.12
        for run in paragraph.runs:
            run.font.name = "Arial"
            run.font.size = Pt(size)
            run.font.bold = bold
            run.font.color.rgb = RGBColor.from_string(color)
    return shape


class EventDeck:
    def __init__(self, program):
        self.program = program
        self.assets = json.loads(Path(program["assets"]).read_text())
        self.deck = Presentation(program["template"])
        for slide_id in list(self.deck.slides._sldIdLst):
            self.deck.part.drop_rel(slide_id.rId)
            self.deck.slides._sldIdLst.remove(slide_id)
        self.blank = next(layout for layout in self.deck.slide_layouts if layout.name.lower() == "blank")
        self.manifest = []

    def slide(self, kind, item, **details):
        slide = self.deck.slides.add_slide(self.blank)
        for shape in list(slide.shapes):
            if shape.is_placeholder:
                shape._element.getparent().remove(shape._element)
        self.manifest.append({"slide": len(self.deck.slides), "kind": kind, "item": item, **details})
        return slide

    def card(self, zh, en, detail="", kind="section"):
        slide = self.slide(kind, zh)
        add_text(slide, zh, 1.9, 1.6, 9.7, 1.2, 52, bold=True)
        add_text(slide, en, 1.9, 3.0, 9.7, 1.25, 35, WHITE)
        if detail:
            add_text(slide, detail, 1.9, 4.8, 9.7, 1.3, 25)
        return slide

    def maximized_lyric_body(self, slide, zh, en, pinyin, max_size=96, render=True):
        # Preserve pagination, fitting the words inside the existing safe area.
        width = 9.7 * 72 * 0.99
        available = 5.45 * 72
        top = 1.1
        if pinyin:
            pairs = list(zip(zh.splitlines(), en.splitlines(), strict=True))
            for size in range(max_size, 47, -1):
                roman_size = round(size * 28 / 48)
                blocks = [(visual_lines(c, size, width), visual_lines(p, roman_size, width)) for c, p in pairs]
                if any(len(c) != 1 or len(p) != 1 for c, p in blocks):
                    continue
                heights = [(measured_height(c, size), measured_height(p, roman_size)) for c, p in blocks]
                height = sum(c + p + 8 for c, p in heights) + max(0, len(pairs) - 1) * 20
                if height <= available:
                    break
            else:
                raise ValueError("Pinyin lyrics require another page to preserve readable paired lines")
            if not render:
                return size
            y = top + (available - height) / 144
            for (chinese, romanized), (c_height, p_height) in zip(pairs, heights, strict=True):
                add_text(slide, romanized, 1.9, y, 9.7, p_height / 72, roman_size, WHITE, fixed_font=True)
                y += (p_height + 8) / 72
                add_text(slide, chinese, 1.9, y, 9.7, c_height / 72, size, fixed_font=True)
                y += (c_height + 20) / 72
        elif zh and en:
            for size in range(max_size, 47, -1):
                english_size = round(size * 0.75)
                chinese_lines = visual_lines(zh, size, width)
                english_lines = visual_lines(en, english_size, width)
                c_height = measured_height(chinese_lines, size)
                e_height = measured_height(english_lines, english_size)
                height = c_height + e_height + 24
                if len(chinese_lines) + len(english_lines) <= 4 and height <= available:
                    break
            else:
                raise ValueError("Bilingual lyrics require another page to fit four readable lines")
            if not render:
                return size
            y = top + (available - height) / 144
            add_text(slide, "\n".join(chinese_lines), 1.9, y, 9.7, c_height / 72, size, fixed_font=True)
            add_text(
                slide,
                "\n".join(english_lines),
                1.9,
                y + (c_height + 24) / 72,
                9.7,
                e_height / 72,
                english_size,
                WHITE,
                fixed_font=True,
            )
        else:
            for size in range(max_size, (47 if zh else 35), -1):
                lines = visual_lines(zh or en, size, width)
                height = measured_height(lines, size)
                if len(lines) <= 4 and height <= available:
                    break
            else:
                raise ValueError("Lyrics require another page to fit four readable lines")
            if not render:
                return size
            y = top + (available - height) / 144
            add_text(slide, "\n".join(lines), 1.9, y, 9.7, height / 72, size, GOLD if zh else WHITE, fixed_font=True)
        return size

    def lyric(self, item, verse, index, total, zh="", en="", pinyin=False, font_size=None):
        slide = self.slide(
            "lyric",
            item["zh"],
            verse=verse,
            part=index,
            parts=total,
            zh=zh,
            en="" if pinyin else en,
            pinyin=en if pinyin else "",
        )
        title = (f"#{item['number']}  " if item.get("number") else "") + item["zh"]
        number = verse.split()[0]
        marker = chr(9311 + int(number)) if number.isdigit() and 1 <= int(number) <= 20 else number
        cue = "前奏" if verse == "Intro" else marker
        if "副歌" in verse:
            cue += " 副歌"
        add_text(slide, f"{title}  {cue}", 1.9, 0.3, 9.0, 0.55, 27)
        add_text(slide, f"{index} / {total}", 11.0, 0.35, 1.3, 0.45, 24, WHITE, True)
        if self.program.get("maximize_lyric_fonts", False):
            self.maximized_lyric_body(slide, zh, en, pinyin, max_size=font_size or 96)
        elif pinyin:
            chinese_lines, pinyin_lines = zh.splitlines(), en.splitlines()
            if len(chinese_lines) != len(pinyin_lines) or len(chinese_lines) > 2:
                raise ValueError("A pinyin page must have one or two matched Chinese/pinyin lines")
            for i, (chinese, romanized) in enumerate(zip(chinese_lines, pinyin_lines, strict=True)):
                top = 1.65 + i * 2.2
                add_text(slide, romanized, 1.9, top, 9.7, 0.6, 28, WHITE, fixed_font=True)
                add_text(slide, chinese, 1.9, top + 0.65, 9.7, 0.95, 48, fixed_font=True)
        elif zh and en:
            add_text(slide, zh, 1.9, 2.0, 9.7, 1.9, 48, fixed_font=True)
            add_text(slide, en, 1.9, 4.25, 9.7, 2.1, 36, WHITE, fixed_font=True)
        else:
            add_text(slide, zh or en, 1.9, 2.3, 9.7, 3.55, 48 if zh else 36, GOLD if zh else WHITE, fixed_font=True)
        add_text(slide, item.get("en", ""), 1.9, 6.85, 9.7, 0.4, 20)
        return slide

    def song(self, item):
        card = self.card(item["zh"], item["en"], item.get("performer", ""), "song_title")
        if item.get("lyrics_status", "").startswith("needed"):
            card.notes_slide.notes_text_frame.text = (
                "Review draft: title only; exact choir arrangement lyrics will be supplied by the user."
            )
            return
        pages = []
        if item.get("asset_key") == "silent":
            for page in self.assets["songs"]["silent"]:
                for group in group_lines(page["lines"], 20):
                    pages.append((page["verse"], "", "\n".join(group)))
        elif item.get("asset_key"):
            for page in self.assets["songs"][item["asset_key"]]:
                for pairs in group_pairs(page["pairs"]):
                    pages.append((page["verse"], "\n".join(p["zh"] for p in pairs), "\n".join(p["en"] for p in pairs)))
        else:
            _, lyrics = md_to_lyrics(Path(item["resource"]).read_text())
            for marker, lines in lyrics:
                verse = marker.strip("()")
                if item.get("language") == "zh-pinyin":
                    if len(lines) % 2:
                        raise ValueError(f"Unpaired pinyin lyric in {item['resource']}: {marker}")
                    for i in range(0, len(lines), 4):
                        chunk = lines[i : i + 4]
                        pages.append((verse, "\n".join(chunk[1::2]), "\n".join(chunk[::2])))
                elif item.get("language") == "bilingual":
                    if len(lines) % 2:
                        raise ValueError(f"Unpaired bilingual lyric in {item['resource']}: {marker}")
                    pairs = [{"zh": lines[i], "en": lines[i + 1]} for i in range(0, len(lines), 2)]
                    for group in group_pairs(pairs):
                        pages.append((verse, "\n".join(p["zh"] for p in group), "\n".join(p["en"] for p in group)))
                else:
                    for group in group_lines(lines, 14):
                        pages.append((verse, "\n".join(group), ""))
        totals = Counter(page[0] for page in pages)
        indices = Counter()
        pinyin = item.get("language") == "zh-pinyin"
        font_size = None
        if pages and self.program.get("maximize_lyric_fonts") and self.program.get("consistent_song_fonts"):
            font_size = min(self.maximized_lyric_body(None, zh, en, pinyin, render=False) for _, zh, en in pages)
        for verse, zh, en in pages:
            indices[verse] += 1
            self.lyric(item, verse, indices[verse], totals[verse], zh, en, pinyin=pinyin, font_size=font_size)

    def scripture(self, item):
        self.card(item["zh"], item["en"])
        passage = self.assets["scriptures"][item["citation"]]
        for verse in passage["verses"]:
            slide = self.slide("scripture", item["citation"], verse=verse["verse"])
            add_text(slide, passage["label"], 1.9, 0.25, 9.7, 0.6, 34, bold=True)
            add_text(
                slide, f"{verse['verse']}  {verse['zh']}", 1.9, 1.1, 9.7, 2.6, 37, GOLD, align=PP_ALIGN.LEFT, fixed_font=True
            )
            add_text(
                slide, f"{verse['verse']}  {verse['en']}", 1.9, 3.85, 9.7, 3.1, 30, WHITE, align=PP_ALIGN.LEFT, fixed_font=True
            )
            slide.notes_slide.notes_text_frame.text = passage["source_url"]

    def build(self, output):
        cover = self.slide("cover", "山景城中國基督教會 聖誕夜崇拜")
        add_text(cover, "山景城中國基督教會", 1.9, 1.2, 9.7, 1.0, 52, bold=True, fixed_font=True)
        add_text(cover, "聖誕夜崇拜", 1.9, 2.45, 9.7, 1.25, 68, bold=True, fixed_font=True)
        add_text(cover, "MVCCC Christmas Eve Worship", 1.9, 4.0, 9.7, 0.9, 32, WHITE)
        add_text(cover, "December 24, 2026", 1.9, 5.45, 9.7, 0.55, 28)
        for item in self.program["items"]:
            if item["type"] == "song":
                self.song(item)
            elif item["type"] == "scripture":
                self.scripture(item)
            elif item["type"] == "sermon":
                self.card(item["zh"], item["en"], item["speaker_zh"] + "\n" + item["speaker_en"], "sermon")
            else:
                self.card(item["zh"], item["en"])
        self.deck.save(output)
        Path(output).with_suffix(".review.json").write_text(json.dumps(self.manifest, ensure_ascii=False, indent=2) + "\n")
        return self.manifest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--program", required=True)
    parser.add_argument("--pptx", required=True)
    args = parser.parse_args()
    program = json.loads(Path(args.program).read_text())
    manifest = EventDeck(program).build(args.pptx)
    logging.basicConfig(level=logging.INFO)
    logging.info("Created %d slides.", len(manifest))


if __name__ == "__main__":
    main()
