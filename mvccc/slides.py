#!/usr/bin/env python3

# vim: set fileencoding=utf-8 :

from __future__ import annotations

import re
from collections.abc import Generator
from datetime import date, timedelta
from pathlib import Path
from pprint import pformat
from typing import Any

import attr
from absl import app, flags, logging as log
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import PP_PLACEHOLDER
from pptx.enum.text import MSO_AUTO_SIZE, MSO_VERTICAL_ANCHOR, PP_ALIGN
from pptx.util import Inches, Pt

from bible.index import parse_citations
from bible.scripture import BibleVerse, scripture

Pptx = Any

flags.DEFINE_bool("extract_only", False, "extract text from pptx")
flags.DEFINE_string("pptx", "", "The pptx")
flags.DEFINE_string("master_pptx", "mvccc_master_keynote_blue.pptx", "The template pptx")

flags.DEFINE_string("choir", "", "The hymn by choir")
flags.DEFINE_multi_string("hymns", [], "The hymns by congregation")
flags.DEFINE_multi_string("response", [], "The hymn(s) after the teaching")
flags.DEFINE_multi_string("offering", [], "The hymn(s) for the offering")
flags.DEFINE_multi_string("post_offering_sections", [], "Additional section slide(s) after the offering prayer")

flags.DEFINE_multi_string("scripture", [], "The bible scriptures")
flags.DEFINE_string("call_scripture", "", "The calling scripture")
flags.DEFINE_string("memorize", "", "The bible scripture to memorize")  # verse of the week

flags.DEFINE_string("message", "", "The message")
flags.DEFINE_string("messager", "", "The messager")
flags.DEFINE_string("sermon_outline", "", "Markdown sermon outline; ## headings start slides after the speaker slide")

flags.DEFINE_bool("communion", None, "Whether to have communion")

FLAGS = flags.FLAGS

PROCESSED = "processed"

# ------------------------------------------------------------------------------


def next_sunday(today: date | None = None) -> str:
    if today is None:
        today = date.today()
    sunday = today + timedelta(6 - today.weekday())
    return sunday.isoformat()


def extract_slides_text(ppt: Pptx) -> Generator[tuple[int, list[list[str]]], None, None]:
    for idx, slide in enumerate(ppt.slides):
        shape_text_list: list[list[str]] = []
        for shape in slide.shapes:
            if not shape.has_text_frame:
                continue
            paragraph_text_list: list[str] = []
            for paragraph in shape.text_frame.paragraphs:
                paragraph_text_list.append("".join(run.text.replace("\xa0", " ").strip() for run in paragraph.runs))
            while paragraph_text_list and not paragraph_text_list[-1]:
                paragraph_text_list.pop()
            if paragraph_text_list:  # Only add non-empty lists
                shape_text_list.append(paragraph_text_list)

        yield idx, shape_text_list


# ------------------------------------------------------------------------------
#
LAYOUT_NAME_PRELUDE = ("prelude",)
LAYOUT_NAME_MESSAGE = ("message",)
LAYOUT_NAME_HYMN_TITLE = ("hymn_title",)
LAYOUT_NAME_HYMN_LYRICS = ("hymn_lyrics",)
LAYOUT_NAME_SCRIPTURE = ("verse",)
LAYOUT_NAME_MEMORIZE = ("memorize",)
LAYOUT_NAME_TEACHING = ("teaching",)
LAYOUT_NAME_SECTION = ("section",)
LAYOUT_NAME_BLANK = ("blank",)


def _get_slide_layout(ppt: Pptx, layout_names: tuple[str, ...]):
    normalized = {n.strip().lower() for n in layout_names}
    for layout in ppt.slide_layouts:
        if layout.name and layout.name.strip().lower() in normalized:
            return layout
    available = [layout.name for layout in ppt.slide_layouts]
    raise ValueError(f"Could not find slide layout in {layout_names}. Available layouts: {available}")


def _get_placeholder_by_type(container, placeholder_types: tuple[PP_PLACEHOLDER, ...]):
    for placeholder in container.placeholders:
        pf = getattr(placeholder, "placeholder_format", None)
        ptype = getattr(pf, "type", None)
        if ptype is None:
            continue
        if any(ptype == t for t in placeholder_types):
            return placeholder
    available = []
    for placeholder in container.placeholders:
        pf = getattr(placeholder, "placeholder_format", None)
        ptype = getattr(pf, "type", None)
        if ptype is None:
            continue
        available.append(ptype)
    raise ValueError(f"Could not find placeholder types {placeholder_types}. Available placeholder types: {available}")


def _get_body_font_color(template_name: str):
    """Get body text color based on template name."""
    # Known template colors
    if "christmas" in template_name.lower():
        return RGBColor.from_string("F1E2AC")
    if "thanksgiving" in template_name.lower():
        return RGBColor.from_string("800E02")
    if "modern_dark" in template_name.lower():
        return RGBColor.from_string("F6C453")  # Gold
    # Default to white for other dark templates
    return RGBColor(255, 255, 255)


def add_verse_footnote(slide, verse_marker: str | None, ppt: Pptx, font_color=None) -> None:
    verse_marker = (verse_marker or "").strip()
    if not verse_marker:
        return

    label = verse_marker
    width = Inches(1.5)
    height = Inches(0.4)
    margin = Inches(0.25)
    left = max(Inches(0.1), ppt.slide_width - width - margin)
    top = margin

    textbox = slide.shapes.add_textbox(left, top, width, height)
    textbox.text_frame.clear()
    paragraph = textbox.text_frame.paragraphs[0]
    paragraph.text = label
    paragraph.alignment = PP_ALIGN.RIGHT

    for run in paragraph.runs:
        run.font.size = Pt(18)
        if font_color:
            run.font.color.rgb = font_color
        else:
            run.font.color.rgb = RGBColor(255, 255, 255)

    textbox.text_frame.margin_bottom = 0
    textbox.text_frame.margin_top = 0
    textbox.text_frame.margin_left = 0
    textbox.text_frame.margin_right = 0


def apply_font_style(text_frame, font_size: Pt | None = None, alignment: PP_ALIGN | None = None):
    if text_frame is None:
        return
    for paragraph in text_frame.paragraphs:
        if alignment is not None:
            paragraph.alignment = alignment
        if font_size is None:
            continue
        if paragraph.runs:
            for run in paragraph.runs:
                run.font.size = font_size
        else:
            run = paragraph.add_run()
            run.font.size = font_size


_PUNCTUATION = r"[，。；﹔！？、：,.;!?:]"


def _format_lyrics_line(line: str) -> str:
    line = re.sub(_PUNCTUATION + r"+$", "", line.rstrip())
    line = re.sub(_PUNCTUATION, "  ", line)
    return line


def _normalize_scripture_text(text: str) -> str:
    return text.replace(" 神", "神").replace("\u3000神", "神")


def _join_scripture_citations(citations: str | list[str]) -> str:
    if isinstance(citations, str):
        return citations.strip()
    return ";".join(c.strip() for c in citations if c and c.strip())


@attr.s
class Prelude:
    message: str = attr.ib()
    picture: str = attr.ib()

    def add_to(self, ppt: Pptx, padding="") -> Pptx:
        slide = ppt.slides.add_slide(_get_slide_layout(ppt, LAYOUT_NAME_PRELUDE))
        # Try TITLE first, fall back to BODY if not available
        try:
            title = _get_placeholder_by_type(slide, (PP_PLACEHOLDER.TITLE, PP_PLACEHOLDER.CENTER_TITLE))
        except ValueError:
            title = _get_placeholder_by_type(slide, (PP_PLACEHOLDER.BODY,))
        picture = _get_placeholder_by_type(slide, (PP_PLACEHOLDER.PICTURE, PP_PLACEHOLDER.OBJECT))

        title.text = padding + self.message
        picture.insert_picture(self.picture)

        return ppt


@attr.s
class Message:
    message: str = attr.ib()

    def add_to(self, ppt: Pptx, padding="") -> Pptx:
        slide = ppt.slides.add_slide(_get_slide_layout(ppt, LAYOUT_NAME_MESSAGE))
        body = _get_placeholder_by_type(slide, (PP_PLACEHOLDER.BODY,))
        left_margin = Inches(0.5)
        top_margin = Inches(1.2)
        body.left = left_margin
        body.top = top_margin
        body.width = max(Inches(1), ppt.slide_width - left_margin * 2)
        body.height = max(Inches(1), ppt.slide_height - top_margin * 2)
        if body.has_text_frame:
            body.text_frame.vertical_anchor = MSO_VERTICAL_ANCHOR.MIDDLE

        lines = self.message.splitlines()
        while lines and not lines[0].strip():
            lines.pop(0)
        while lines and not lines[-1].strip():
            lines.pop()
        message = "\n".join(lines)
        body.text = padding + message if message else ""
        apply_font_style(body.text_frame, font_size=Pt(72), alignment=PP_ALIGN.LEFT)

        for paragraph in reversed(body.text_frame.paragraphs):
            if paragraph.text.strip():
                paragraph.alignment = PP_ALIGN.RIGHT
                break

        return ppt


@attr.s
class Hymn:
    filename: str = attr.ib()
    lyrics: list[tuple[str, list[str]]] = attr.ib()
    title: str | None = attr.ib(default=None)
    number: str | None = attr.ib(default=None)
    page_order: list[int] | None = attr.ib(default=None)

    def add_to(self, ppt: Pptx) -> Pptx:
        hymn_title = self.title or Path(self.filename).stem
        hymn_title = re.sub(r"\(\d+\)$", "", hymn_title).rstrip()
        hymn_title = re.sub(r"^\d+[_-]", "", hymn_title)

        show_hymnal_number = self.number and int(self.number) <= 524
        display_title = f"教會聖詩 #{self.number}\n《{hymn_title}》" if show_hymnal_number else f"《{hymn_title}》"

        title_slide = ppt.slides.add_slide(_get_slide_layout(ppt, LAYOUT_NAME_HYMN_TITLE))
        title_holder = _get_placeholder_by_type(title_slide, (PP_PLACEHOLDER.TITLE, PP_PLACEHOLDER.CENTER_TITLE))
        title_holder.text = display_title

        if title_holder.has_text_frame:
            paragraphs = list(title_holder.text_frame.paragraphs)
            if show_hymnal_number:
                if len(paragraphs) >= 1:
                    paragraphs[0].font.size = Pt(40)
                if len(paragraphs) >= 2:
                    paragraphs[1].font.size = Pt(80)
                    paragraphs[1].font.bold = True
            else:
                if len(paragraphs) >= 1:
                    paragraphs[0].font.size = Pt(80)
                    paragraphs[0].font.bold = True

        try:
            paragraph_holder = _get_placeholder_by_type(title_slide, (PP_PLACEHOLDER.BODY,))
            paragraph_holder.text = ""
        except ValueError:
            pass

        layout = _get_slide_layout(ppt, LAYOUT_NAME_HYMN_LYRICS)
        layout_body = _get_placeholder_by_type(layout, (PP_PLACEHOLDER.BODY,))
        # Keynote imports placeholder autosizing from the layout as well as the slide.
        layout_body.text_frame.auto_size = MSO_AUTO_SIZE.TEXT_TO_FIT_SHAPE
        defaults = layout_body._element.xpath(".//a:defRPr[@sz]")
        font_size = int(defaults[0].get("sz")) / 100 if defaults else 76
        order = self.page_order if self.page_order is not None else list(range(1, len(self.lyrics) + 1))
        if any(page < 1 or page > len(self.lyrics) for page in order):
            raise ValueError(f"Invalid lyric page order for {self.filename}: {order}")
        omitted = [page for page in range(1, len(self.lyrics) + 1) if page not in order]
        for page, hidden in [(page, False) for page in order] + [(page, True) for page in omitted]:
            verse_marker, paragraph = self.lyrics[page - 1]
            if not paragraph or not any(line.strip() for line in paragraph):
                continue

            slide = ppt.slides.add_slide(_get_slide_layout(ppt, LAYOUT_NAME_HYMN_LYRICS))
            if hidden:
                slide._element.set("show", "0")
            paragraph_holder = _get_placeholder_by_type(slide, (PP_PLACEHOLDER.BODY,))
            if paragraph_holder.has_text_frame:
                paragraph_holder.text_frame.vertical_anchor = MSO_VERTICAL_ANCHOR.MIDDLE
            if paragraph:
                paragraph = [_format_lyrics_line(line) for line in paragraph]
            paragraph_holder.text = "\n".join(paragraph)
            text_frame = paragraph_holder.text_frame
            text_frame.auto_size = MSO_AUTO_SIZE.TEXT_TO_FIT_SHAPE
            text_frame.word_wrap = False
            for text_paragraph in text_frame.paragraphs:
                text_paragraph.font.size = Pt(font_size)
                text_paragraph.alignment = PP_ALIGN.CENTER
                text_paragraph.line_spacing = Pt(font_size * 1.25)
                text_paragraph.space_before = Pt(0)
                text_paragraph.space_after = Pt(0)
                for run in text_paragraph.runs:
                    run.font.size = Pt(font_size)
                    run.font.color.rgb = _get_body_font_color(FLAGS.master_pptx)
            font_color = _get_body_font_color(FLAGS.master_pptx)
            add_verse_footnote(slide, verse_marker, ppt, font_color)

        return ppt


def search_hymn_md(keyword: str, basepath: Path | None = None) -> list[Hymn]:
    if basepath is None:
        basepath = Path(PROCESSED)

    keyword, separator, selection = keyword.partition("@")
    page_order = None
    if separator:
        if not re.fullmatch(r"[1-9]\d*(,[1-9]\d*)*", selection):
            raise ValueError(f"Invalid hymn page order: {selection!r}; expected @1,2,3")
        page_order = [int(page) for page in selection.split(",")]
    keyword = keyword.replace(".pptx", "").replace(".md", "")
    ptn = f"**/*{keyword}*.md"
    glob = basepath.glob(ptn)
    found = list(glob)

    if not found:
        # Try matching with punctuation stripped from both keyword and filenames
        punctuation = re.compile(r"[，。！？、；：「」『』（）\(\)\.,!?;:\s]")
        stripped_keyword = punctuation.sub("", keyword)
        found = [p for p in basepath.glob("**/*.md") if stripped_keyword in punctuation.sub("", p.stem)]

    if not found:
        interchangebles = [("你", "祢", "袮"), ("寶", "寳"), ("他", "祂"), ("于", "於"), ("牆", "墻")]
        for t in interchangebles:
            for w in t:
                if w not in ptn:
                    continue
                for w1 in t:
                    if w == w1:
                        continue
                    glob = basepath.glob(ptn.replace(w, w1))
                    found = list(glob)
                    if found:
                        break

    if not found:
        log.warning(f"can not find anything match {ptn}. Creating placeholder slides.")
        placeholder_hymn = Hymn(filename=keyword, title=keyword, lyrics=[("", ["(歌詞待補充)"])])
        return [placeholder_hymn]

    if len(found) > 1:
        log.warning(f"found more than 1 files for {ptn}. {[p.as_posix() for p in found]}")

    found = [path for path in found if path.stem == keyword] + [path for path in found if path.stem != keyword]

    result: list[Hymn] = []
    for path in found:
        from hymns.hymn_md import md_to_lyrics

        md_content = path.read_text(encoding="utf-8")
        hymn_title, lyrics = md_to_lyrics(md_content)

        hymn_number = None
        number_match = re.match(r"^(\d+)[_-]", path.stem)
        if number_match:
            hymn_number = number_match.group(1)

        if page_order and max(page_order) > len(lyrics):
            raise ValueError(f"Page order exceeds the {len(lyrics)} lyric pages in {path}")
        hymn = Hymn(path.name, lyrics, title=hymn_title, number=hymn_number, page_order=page_order)
        log.info(f"keyword={keyword}, lyrics=\n{pformat(hymn.lyrics)}")
        result.append(hymn)

    return result


@attr.s
class Section:
    title: str = attr.ib()

    def add_to(self, ppt: Pptx) -> Pptx:
        slide = ppt.slides.add_slide(_get_slide_layout(ppt, LAYOUT_NAME_SECTION))
        # Try TITLE first, fall back to BODY if not available
        try:
            title_ph = _get_placeholder_by_type(slide, (PP_PLACEHOLDER.TITLE, PP_PLACEHOLDER.CENTER_TITLE))
        except ValueError:
            title_ph = _get_placeholder_by_type(slide, (PP_PLACEHOLDER.BODY,))
        title_ph.text = self.title

        return ppt


@attr.s
class Scripture:
    citations: str = attr.ib()
    cite_verses: dict[str, list[BibleVerse]] = attr.ib()

    def add_to(self, ppt: Pptx, padding="") -> Pptx:
        message = None
        for cite, verses in self.cite_verses.items():
            for idx, bv in enumerate(verses):
                if idx % 2 == 0:
                    slide = ppt.slides.add_slide(_get_slide_layout(ppt, LAYOUT_NAME_SCRIPTURE))
                    title_ph = _get_placeholder_by_type(slide, (PP_PLACEHOLDER.TITLE, PP_PLACEHOLDER.CENTER_TITLE))
                    message = _get_placeholder_by_type(slide, (PP_PLACEHOLDER.BODY,))
                    title_ph.text = cite
                    message.text = ""
                if message:
                    verse_text = _normalize_scripture_text(bv.text)
                    message.text += ("" if idx % 2 == 0 else "\n") + f"{padding}{bv.verse}\u3000{verse_text}"

        return ppt


def to_scripture(citations: str) -> Scripture:
    bible = scripture()
    cite_verses = bible.search(list(parse_citations(citations).items()))
    for cite, verses in cite_verses.items():
        log.info(f"citation={cite}, verses=\n{pformat(verses)}")

    return Scripture(citations, cite_verses)


@attr.s
class Memorize:
    citation: str = attr.ib()
    verses: list[BibleVerse] = attr.ib()

    def add_to(self, ppt: Pptx, padding="\u3000\u3000") -> Pptx:
        slide = ppt.slides.add_slide(_get_slide_layout(ppt, LAYOUT_NAME_MEMORIZE))
        title_ph = _get_placeholder_by_type(slide, (PP_PLACEHOLDER.TITLE, PP_PLACEHOLDER.CENTER_TITLE))
        message = _get_placeholder_by_type(slide, (PP_PLACEHOLDER.BODY,))
        title_ph.text = "本週金句"
        verse_text = "".join(_normalize_scripture_text(bv.text) for bv in self.verses)
        message.text = padding + verse_text + f"\n— {self.citation}"

        for paragraph in reversed(message.text_frame.paragraphs):
            if paragraph.text.strip():
                paragraph.alignment = PP_ALIGN.RIGHT
                break

        return ppt


@attr.s
class Teaching:
    title: str = attr.ib()
    message: str = attr.ib()
    messenger: str = attr.ib()

    def add_to(self, ppt: Pptx) -> Pptx:
        slide = ppt.slides.add_slide(_get_slide_layout(ppt, LAYOUT_NAME_TEACHING))
        title_ph = _get_placeholder_by_type(slide, (PP_PLACEHOLDER.TITLE, PP_PLACEHOLDER.CENTER_TITLE))
        # Try to get BODY, if not available, put all content in title
        try:
            body = _get_placeholder_by_type(slide, (PP_PLACEHOLDER.BODY,))
            title_ph.text = self.message
            body.text = self.messenger
        except ValueError:
            # No BODY placeholder, combine all in title
            title_ph.text = f"{self.message}\n{self.messenger}"

        return ppt


@attr.s
class Blank:
    def add_to(self, ppt: Pptx) -> Pptx:
        _ = ppt.slides.add_slide(_get_slide_layout(ppt, LAYOUT_NAME_BLANK))

        return ppt


@attr.s
class OutlinePage:
    title: str = attr.ib()
    lines: list[str] = attr.ib()

    def add_to(self, ppt: Pptx) -> Pptx:
        slide = ppt.slides.add_slide(_get_slide_layout(ppt, LAYOUT_NAME_SCRIPTURE))
        title = _get_placeholder_by_type(slide, (PP_PLACEHOLDER.TITLE, PP_PLACEHOLDER.CENTER_TITLE))
        body = _get_placeholder_by_type(slide, (PP_PLACEHOLDER.BODY,))
        title.text = self.title
        body.text = "\n".join(self.lines)
        if "christmas" in FLAGS.master_pptx.lower():
            # Keep sermon text clear of the Christmas ornaments at both edges.
            for holder in (title, body):
                holder.left = Inches(1.8)
                holder.width = ppt.slide_width - Inches(3.3)
            title.top = Inches(0.3)
            title.height = Inches(1.0)
            body.top = Inches(1.55)
            body.height = ppt.slide_height - Inches(2.0)
        body.text_frame.auto_size = MSO_AUTO_SIZE.TEXT_TO_FIT_SHAPE
        body.text_frame.word_wrap = True
        apply_font_style(title.text_frame, font_size=Pt(42), alignment=PP_ALIGN.CENTER)
        apply_font_style(body.text_frame, font_size=Pt(40), alignment=PP_ALIGN.LEFT)
        for holder in (title, body):
            for paragraph in holder.text_frame.paragraphs:
                for run in paragraph.runs:
                    run.font.color.rgb = _get_body_font_color(FLAGS.master_pptx)
        return ppt


def read_sermon_outline(path: str) -> list[OutlinePage]:
    pages: list[OutlinePage] = []
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        if line.startswith("## "):
            pages.append(OutlinePage(line[3:].strip(), []))
        elif line.strip() and not line.startswith("# "):
            if not pages:
                raise ValueError("Sermon outline content must follow a ## slide heading")
            pages[-1].lines.append(line.rstrip())
    return pages


def mvccc_slides(
    hymns: list[str],
    scripture: str | list[str],
    call_scripture: str,
    memorize: str,
    message: str,
    messager: str,
    choir: str,
    response: list[str],
    offering: list[str],
    post_offering_sections: list[str],
    communion: bool,
    sermon_outline: str = "",
) -> list[Any]:
    scripture = _join_scripture_citations(scripture)
    slides: list[Any] = [
        Message("""
惟耶和華在他的聖殿中；
全地的人，都當在他面前肅敬靜默。

               -- 哈巴谷書 2:20
"""),
    ]
    hymn = search_hymn_md("聖哉聖哉聖哉")
    slides.append(hymn[0])

    slides.append(Section("宣  召"))
    if call_scripture:
        slides.append(to_scripture(call_scripture))

    slides.append(Section("頌  讚"))
    for kw in hymns:
        r = search_hymn_md(kw)
        slides.append(r[0])

    slides.append(Section("祈  禱"))

    slides.append(Section("讀  經"))

    slides.append(to_scripture(scripture))
    for cite, verses in to_scripture(memorize).cite_verses.items():
        slides.append(Memorize(cite, verses))
        break
    slides.append(Blank())

    slides.append(Section("獻  詩"))
    if choir:
        hymn = search_hymn_md(choir)[0]
        slides.append(hymn)

    slides.append(Teaching("信息", f"「{message}」", f"{messager}"))

    if sermon_outline:
        slides.extend(read_sermon_outline(sermon_outline))

    slides.append(Section("回  應"))
    for kw in response:
        hymn = search_hymn_md(kw)[0]
        slides.append(hymn)

    for kw in offering:
        hymn = search_hymn_md(kw)[0]
        slides.append(hymn)

    slides.append(Section("奉 獻 禱 告"))

    for section in post_offering_sections:
        slides.append(Section(section))

    if communion:
        slides.append(Section("聖  餐"))

    slides.append(Section("歡 迎 您"))
    slides.append(Section("家 事 分 享"))

    hymn = search_hymn_md("三一頌")[0]
    slides.append(hymn)

    slides.append(Section("祝  福"))
    slides.append(Section("默  禱"))
    slides.append(Blank())

    return slides


def to_pptx(slides: list, master_slide: Pptx) -> Pptx:
    # Create a new presentation using the master template's layouts
    # but without any of the master's existing slides
    ppt = Presentation(FLAGS.master_pptx)

    # Remove all existing slides from the template
    while len(ppt.slides) > 0:
        r_id = ppt.slides._sldIdLst[0].rId
        ppt.part.drop_rel(r_id)
        del ppt.slides._sldIdLst[0]

    for slide in slides:
        slide.add_to(ppt)

    return ppt


# ------------------------------------------------------------------------------


def main(argv):
    del argv

    if FLAGS.extract_only:
        ppt = Presentation(FLAGS.pptx)

        for _idx, _text in extract_slides_text(ppt):
            pass
        return

    slides = mvccc_slides(
        hymns=FLAGS.hymns,
        scripture=FLAGS.scripture,
        call_scripture=FLAGS.call_scripture,
        memorize=FLAGS.memorize,
        message=FLAGS.message,
        messager=FLAGS.messager,
        choir=FLAGS.choir,
        response=FLAGS.response,
        offering=FLAGS.offering,
        post_offering_sections=FLAGS.post_offering_sections,
        communion=FLAGS.communion,
        sermon_outline=FLAGS.sermon_outline,
    )
    master = Presentation(FLAGS.master_pptx)
    ppt = to_pptx(slides, master)
    ppt.save(FLAGS.pptx)


if __name__ == "__main__":
    app.run(main)
