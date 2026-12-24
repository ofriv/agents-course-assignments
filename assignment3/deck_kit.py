"""Low-level python-pptx helpers for Hebrew (RTL) slides with Python (LTR) code.

The text-box/rectangle approach and the navy/teal palette are adapted from
slide_kit.py in ed-donner/agents (MIT, Copyright (c) 2025 Ed Donner).
The RTL, bidi, code and table handling is new.
"""

import io
import keyword
import re
import tokenize

from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_CONNECTOR, MSO_SHAPE, PP_PLACEHOLDER
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.opc.constants import RELATIONSHIP_TYPE as RT
from pptx.oxml.ns import qn
from pptx.util import Emu, Inches, Pt

NAVY = RGBColor(0x0A, 0x25, 0x40)
TEAL = RGBColor(0x00, 0x7A, 0x6B)
WHITE = RGBColor(0xFF, 0xFF, 0xFF)
INK = RGBColor(0x1B, 0x2A, 0x3A)
CODE_BG = RGBColor(0xF1, 0xF4, 0xF8)
MUTED = RGBColor(0xC3, 0xCD, 0xD8)
GRAY = RGBColor(0x56, 0x63, 0x72)
# One color per abstraction level. White text on each of them has a contrast above 4.5:1.
LEVEL_COLORS = (TEAL, RGBColor(0x1D, 0x5F, 0xBF), RGBColor(0x6B, 0x3F, 0xA0), RGBColor(0xB0, 0x4A, 0x0E))
CODE_COLORS = {"keyword": RGBColor(0x8A, 0x1C, 0x7C), "string": RGBColor(0x1A, 0x6E, 0x33),
               "comment": GRAY, "number": RGBColor(0x0B, 0x57, 0xA8)}

HEBREW_FONT = "Arial"
CODE_FONT = "Courier New"
SLIDE_W, SLIDE_H = 13.333, 7.5
MARGIN, BAR_H = 0.6, 1.15
COVER, CONTENT = "Cover", "Content"

FOOTER_PLACEHOLDERS = (PP_PLACEHOLDER.DATE, PP_PLACEHOLDER.FOOTER, PP_PLACEHOLDER.SLIDE_NUMBER)
# Python 3.12 splits an f-string into several tokens.
STRING_TOKENS = {tokenize.STRING, *(getattr(tokenize, n) for n in ("FSTRING_START", "FSTRING_MIDDLE", "FSTRING_END")
                                    if hasattr(tokenize, n))}

LRM = "\u200e"
# A Latin token that starts or ends with punctuation, e.g. "@tool" or "invoke()".
_LTR_TOKEN = re.compile(r"[@/._\[(\"']*[A-Za-z][A-Za-z0-9_@/.=\[\]()\"'-]*")


def bidi(text: str) -> str:
    """Pin punctuation to its Latin token so RTL layout does not move it."""

    def pin(match: re.Match) -> str:
        token = match.group()
        # Sentence punctuation and unmatched brackets belong to the Hebrew text.
        head = tail = ""
        while token[-1] in ".-":
            token, tail = token[:-1], token[-1] + tail
        for opening, closing in ("()", "[]"):
            if token[0] == opening and token[-1] == closing:
                token, head, tail = token[1:-1], head + opening, closing + tail
            while token.endswith(closing) and token.count(closing) > token.count(opening):
                token, tail = token[:-1], closing + tail
            while token.startswith(opening) and token.count(opening) > token.count(closing):
                token, head = token[1:], head + opening
        left = LRM if not token[0].isalnum() else ""
        right = LRM if not token[-1].isalnum() else ""
        return f"{head}{left}{token}{right}{tail}"

    return _LTR_TOKEN.sub(pin, text)


def tint(color, amount=0.85):
    """Mix a color with white."""
    return RGBColor(*(round(c + (255 - c) * amount) for c in color))


# --- Presentation and layouts ----------------------------------------------------------

def _place(shape, left, top, width, height):
    shape.left, shape.top, shape.width, shape.height = map(Inches, (left, top, width, height))


def _set_theme_colors(master):
    """Put the palette in the theme, so that it is what PowerPoint offers when someone edits the deck."""
    part = master.part.part_related_by(RT.THEME)
    xml = part.blob.decode("utf-8")
    for name, color in {"dk2": NAVY, "lt2": CODE_BG,
                        **{f"accent{i}": c for i, c in enumerate(LEVEL_COLORS, 1)}}.items():
        xml = re.sub(rf'(<a:{name}>\s*<a:srgbClr val=")[0-9A-Fa-f]{{6}}', rf"\g<1>{color}", xml)
    part._blob = xml.encode("utf-8")


def new_presentation(title=""):
    """A 16:9 presentation with two layouts, Cover and Content, that have real title placeholders."""
    prs = Presentation()
    prs.slide_width, prs.slide_height = Inches(SLIDE_W), Inches(SLIDE_H)
    prs.core_properties.title, prs.core_properties.language = title, "he-IL"
    _set_theme_colors(prs.slide_master)

    layouts = prs.slide_layouts
    cover, content = layouts.get_by_name("Title Slide"), layouts.get_by_name("Title Only")
    for layout in list(layouts):
        if layout not in (cover, content):
            layouts.remove(layout)
    cover.name, content.name = COVER, CONTENT
    for shape in list(prs.slide_master.placeholders) + list(cover.placeholders) + list(content.placeholders):
        if shape.placeholder_format.type in FOOTER_PLACEHOLDERS:
            shape._element.getparent().remove(shape._element)

    cover.background.fill.solid()
    cover.background.fill.fore_color.rgb = NAVY
    heading, subtitle = cover.placeholders
    _place(heading, MARGIN, 2.0, SLIDE_W - 2 * MARGIN, 1.7)
    _place(subtitle, MARGIN, 4.2, SLIDE_W - 2 * MARGIN, 1.0)
    # The title bar is the title placeholder itself, so no separate rectangle is needed on each slide.
    bar = content.placeholders[0]
    _place(bar, 0, 0, SLIDE_W, BAR_H)
    bar.fill.solid()
    bar.fill.fore_color.rgb = NAVY
    return prs


def add_page(prs, layout=CONTENT):
    return prs.slides.add_slide(prs.slide_layouts.get_by_name(layout))


# --- Text ------------------------------------------------------------------------------

def _run(paragraph, text, size, color, bold, font_name, lang):
    run = paragraph.add_run()
    run.text = text
    run.font.size, run.font.bold, run.font.name = Pt(size), bold, font_name
    run.font.color.rgb = color
    r_pr = run._r.get_or_add_rPr()
    r_pr.set("lang", lang)
    # Hebrew glyphs use the complex-script font, which python-pptx does not expose.
    r_pr.find(qn("a:latin")).addnext(
        r_pr.makeelement(qn("a:cs"), {"typeface": font_name})
    )


def _direction(paragraph, rtl, align=None):
    paragraph.alignment = align or (PP_ALIGN.RIGHT if rtl else PP_ALIGN.LEFT)
    paragraph._p.get_or_add_pPr().set("rtl", "1" if rtl else "0")


def _write(paragraph, text, size, color, bold, align=None):
    _run(paragraph, bidi(text), size, color, bold, HEBREW_FONT, "he-IL")
    _direction(paragraph, True, align)


def _fill_frame(frame, lines, size, color, bold, *, align=None, tight=False, middle=False):
    frame.word_wrap = True
    frame.vertical_anchor = MSO_ANCHOR.MIDDLE if middle else MSO_ANCHOR.TOP
    for i, line in enumerate([lines] if isinstance(lines, str) else lines):
        paragraph = frame.paragraphs[0] if i == 0 else frame.add_paragraph()
        _write(paragraph, line, size, color, bold, align)
        if i and not tight:
            paragraph.space_before = Pt(8)


def add_text(slide, left, top, width, height, lines, size, *, color=INK, bold=False, name=None,
             middle=False, tight=False, center=False):
    box = slide.shapes.add_textbox(Inches(left), Inches(top), Inches(width), Inches(height))
    if name:
        box.name = name
    _fill_frame(box.text_frame, lines, size, color, bold, tight=tight, middle=middle,
                align=PP_ALIGN.CENTER if center else None)
    return box


def write_page_number(slide, left, top, width, height, number, size=16):
    """A real slide-number field, so it stays right if slides are moved."""
    box = add_text(slide, left, top, width, height, str(number), size, color=GRAY, name="page number")
    run = box.text_frame.paragraphs[0].runs[0]._r
    field = run.makeelement(qn("a:fld"), {"id": "{B6F15528-21DE-4FAA-801E-634DDDAF4B2B}", "type": "slidenum"})
    run.addprevious(field)
    field.extend(list(run))
    run.getparent().remove(run)
    return box


# --- Shapes ----------------------------------------------------------------------------

def add_shape(slide, kind, left, top, width, height, color, *, line=None, name=None):
    shape = slide.shapes.add_shape(kind, Inches(left), Inches(top), Inches(width), Inches(height))
    # The default style adds a shadow in some viewers, even when the shape says that it has none.
    shape._element.remove(shape._element.find(qn("p:style")))
    shape.fill.solid()
    shape.fill.fore_color.rgb = color
    if line:
        shape.line.color.rgb, shape.line.width = line, Pt(1.75)
    else:
        shape.line.fill.background()
    if name:
        shape.name = name
    return shape


def add_rect(slide, left, top, width, height, color):
    return add_shape(slide, MSO_SHAPE.RECTANGLE, left, top, width, height, color)


def add_arrow_left(slide, left, top, width, height):
    return add_shape(slide, MSO_SHAPE.LEFT_ARROW, left, top, width, height, GRAY)


def add_label(slide, kind, left, top, width, height, text, size, color, *, fill, line=None, bold=True, name=None):
    """A shape with centered text and small margins, for diagram nodes and number chips."""
    shape = add_shape(slide, kind, left, top, width, height, fill, line=line, name=name)
    frame = shape.text_frame
    frame.margin_left = frame.margin_right = Inches(0.04)
    frame.margin_top = frame.margin_bottom = Inches(0.02)
    _fill_frame(frame, text, size, color, bold, align=PP_ALIGN.CENTER, tight=True, middle=True)
    return shape


TOP_SITE, LEFT_SITE, BOTTOM_SITE, RIGHT_SITE = range(4)  # Connection sites of a rectangle.


def connect(slide, source, target, *, beside=False, two_way=False, color=GRAY):
    """Glue an arrow between two shapes, so it follows them when they are moved in PowerPoint.

    beside: target is to the left of source. Otherwise target is in the row below.
    """
    middle = lambda shape: shape.left + shape.width // 2
    bent = not beside and middle(source) != middle(target)
    line = slide.shapes.add_connector(MSO_CONNECTOR.ELBOW if bent else MSO_CONNECTOR.STRAIGHT, 0, 0, 0, 0)
    line._element.remove(line._element.find(qn("p:style")))  # See add_shape.
    line.begin_connect(source, LEFT_SITE if beside else BOTTOM_SITE)
    line.end_connect(target, RIGHT_SITE if beside else TOP_SITE)
    if bent:
        # An elbow connector starts sideways. Rotate it by 90 degrees so that it leaves downwards.
        x1, y1 = middle(source), source.top + source.height
        x2, y2 = middle(target), target.top
        length, offset = y2 - y1, abs(x2 - x1)
        xfrm = line._element.spPr.find(qn("a:xfrm"))
        for flip in ("flipH", "flipV"):
            xfrm.attrib.pop(flip, None)
        xfrm.set("rot", "5400000")
        if x2 > x1:
            xfrm.set("flipV", "1")
        line.left, line.top = Emu((x1 + x2 - length) // 2), Emu((y1 + y2 - offset) // 2)
        line.width, line.height = Emu(length), Emu(offset)
    line.line.color.rgb, line.line.width = color, Pt(2)
    ends = line.line._get_or_add_ln()
    for tag in ("a:headEnd", "a:tailEnd") if two_way else ("a:tailEnd",):
        ends.append(ends.makeelement(qn(tag), {"type": "triangle", "w": "lg", "len": "med"}))
    return line


def write_notes(slide, text):
    paragraph = slide.notes_slide.notes_text_frame.paragraphs[0]
    _write(paragraph, text, 12, INK, False)


def _fill_placeholder(shape, name, text, size, color, bold):
    shape.name = name
    # Written on the slide too, because the layout check reads margins from the slide.
    shape.text_frame.margin_left = shape.text_frame.margin_right = Inches(0.1 if shape.left else MARGIN + 0.1)
    _fill_frame(shape.text_frame, text, size, color, bold, middle=True)
    return shape


def add_title(slide, text, size=30):
    return _fill_placeholder(slide.shapes.title, "title", text, size, WHITE, True)


def add_subtitle(slide, text):
    return _fill_placeholder(slide.placeholders[1], "subtitle", text, 24, WHITE, False)


# --- Code and tables -------------------------------------------------------------------

def _code_styles(code):
    """Return {line number: [(start, end, style)]} for the parts of Python code that get a color."""
    styles = {}
    try:
        for token in tokenize.generate_tokens(io.StringIO(code).readline):
            kind = ("keyword" if token.type == tokenize.NAME and keyword.iskeyword(token.string)
                    else "string" if token.type in STRING_TOKENS
                    else "comment" if token.type == tokenize.COMMENT
                    else "number" if token.type == tokenize.NUMBER else None)
            for row in range(token.start[0], token.end[0] + 1) if kind else ():
                start = token.start[1] if row == token.start[0] else 0
                end = token.end[1] if row == token.end[0] else None
                styles.setdefault(row, []).append((start, end, kind))
    except (tokenize.TokenError, SyntaxError):
        pass  # Plain output such as "AI Engineering: Python" may not be valid Python.
    return styles


def add_code(slide, left, top, width, height, code, size=16, name="code", *, python=True,
             highlight=(), accent=TEAL, middle=False):
    """Left-to-right code. highlight holds 1-based numbers of lines to emphasize."""
    spacing, inset = round(size * 1.19, 1), 0.05
    add_rect(slide, left, top, width, height, CODE_BG)
    for number in highlight:
        y = top + inset + (number - 1) * spacing / 72
        add_rect(slide, left, y, width, spacing / 72, tint(accent, 0.82))
        add_rect(slide, left, y, 0.07, spacing / 72, accent)
    box = slide.shapes.add_textbox(Inches(left), Inches(top), Inches(width), Inches(height))
    box.name = name
    frame = box.text_frame
    frame.word_wrap = True
    frame.margin_left = Inches(0.18)
    frame.vertical_anchor = MSO_ANCHOR.MIDDLE if middle else MSO_ANCHOR.TOP
    styles = _code_styles(code) if python else {}
    for i, line in enumerate(code.split("\n")):
        paragraph = frame.paragraphs[0] if i == 0 else frame.add_paragraph()
        paragraph.line_spacing = Pt(spacing)  # Exact, so the highlight stays behind its line.
        position = 0
        for start, end, kind in styles.get(i + 1, []):
            end = len(line) if end is None else end
            for part, color in ((line[position:start], INK), (line[start:end], CODE_COLORS[kind])):
                if part:
                    _run(paragraph, part, size, color, color is CODE_COLORS["keyword"], CODE_FONT, "en-US")
            position = end
        if line[position:] or not line:
            _run(paragraph, line[position:], size, INK, False, CODE_FONT, "en-US")
        _direction(paragraph, False)
    return box


def add_table(slide, left, top, width, height, rows, size=16, *, widths=None, links=None, name="table",
              accent=None):
    """rows[0] is the header; column 0 is displayed on the right.

    Columns are placed in reverse instead of using the table rtl flag, which some
    viewers ignore. The lecture 5 deck does the same.
    accent, if given, colors the first column. widths are column widths in inches, and links maps (row, column) to a URL.
    """
    frame = slide.shapes.add_table(len(rows), len(rows[0]), Inches(left), Inches(top),
                                   Inches(width), Inches(height))
    frame.name = name
    table = frame.table
    for column, inches in zip(table.columns, reversed(widths or [])):
        column.width = Inches(inches)
    for r, row in enumerate(rows):
        for c, value in enumerate(reversed(row)):
            cell = table.cell(r, c)
            cell.vertical_anchor = MSO_ANCHOR.MIDDLE
            cell.fill.solid()
            cell.fill.fore_color.rgb = NAVY if r == 0 else (CODE_BG if r % 2 else WHITE)
            paragraph = cell.text_frame.paragraphs[0]
            first = accent is not None and c == len(row) - 1
            _write(paragraph, value, size, WHITE if r == 0 else accent if first else INK, r == 0 or first)
            if url := (links or {}).get((r, len(row) - 1 - c)):
                paragraph.runs[0].hyperlink.address = url
    return frame
