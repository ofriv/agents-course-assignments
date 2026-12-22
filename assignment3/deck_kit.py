"""Low-level python-pptx helpers for Hebrew (RTL) slides with Python (LTR) code.

The text-box/rectangle approach and the navy/teal palette are adapted from
slide_kit.py in ed-donner/agents (MIT, Copyright (c) 2025 Ed Donner).
The RTL, bidi, code and table handling is new.
"""

import re

from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.oxml.ns import qn
from pptx.util import Inches, Pt

NAVY = RGBColor(0x0A, 0x25, 0x40)
TEAL = RGBColor(0x00, 0x8F, 0x7D)
WHITE = RGBColor(0xFF, 0xFF, 0xFF)
INK = RGBColor(0x1B, 0x2A, 0x3A)
CODE_BG = RGBColor(0xEE, 0xF2, 0xF6)

HEBREW_FONT = "Arial"
CODE_FONT = "Courier New"
SLIDE_W, SLIDE_H = 13.333, 7.5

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


def new_presentation():
    prs = Presentation()
    prs.slide_width, prs.slide_height = Inches(SLIDE_W), Inches(SLIDE_H)
    return prs


def _write(paragraph, text, size, color, bold, rtl):
    font_name = HEBREW_FONT if rtl else CODE_FONT
    run = paragraph.add_run()
    run.text = bidi(text) if rtl else text
    run.font.size, run.font.bold, run.font.name = Pt(size), bold, font_name
    run.font.color.rgb = color
    r_pr = run._r.get_or_add_rPr()
    r_pr.set("lang", "he-IL" if rtl else "en-US")
    # Hebrew glyphs use the complex-script font, which python-pptx does not expose.
    r_pr.find(qn("a:latin")).addnext(
        r_pr.makeelement(qn("a:cs"), {"typeface": font_name})
    )
    paragraph.alignment = PP_ALIGN.RIGHT if rtl else PP_ALIGN.LEFT
    paragraph._p.get_or_add_pPr().set("rtl", "1" if rtl else "0")


def add_text(slide, left, top, width, height, lines, size, *, rtl=True,
             color=INK, bold=False, name=None, middle=False, tight=False):
    box = slide.shapes.add_textbox(Inches(left), Inches(top), Inches(width), Inches(height))
    if name:
        box.name = name
    frame = box.text_frame
    frame.word_wrap = True
    if middle:
        frame.vertical_anchor = MSO_ANCHOR.MIDDLE
    for i, line in enumerate([lines] if isinstance(lines, str) else lines):
        paragraph = frame.paragraphs[0] if i == 0 else frame.add_paragraph()
        _write(paragraph, line, size, color, bold, rtl)
        if rtl and i and not tight:
            paragraph.space_before = Pt(8)
    return box


def add_rect(slide, left, top, width, height, color):
    shape = slide.shapes.add_shape(
        MSO_SHAPE.RECTANGLE, Inches(left), Inches(top), Inches(width), Inches(height))
    shape.fill.solid()
    shape.fill.fore_color.rgb = color
    shape.line.fill.background()
    shape.shadow.inherit = False
    return shape


def add_arrow_left(slide, left, top, width, height):
    shape = slide.shapes.add_shape(
        MSO_SHAPE.LEFT_ARROW, Inches(left), Inches(top), Inches(width), Inches(height))
    shape.fill.solid()
    shape.fill.fore_color.rgb = TEAL
    shape.line.fill.background()
    shape.shadow.inherit = False
    return shape


def write_notes(slide, text):
    paragraph = slide.notes_slide.notes_text_frame.paragraphs[0]
    _write(paragraph, text, 12, INK, False, True)


def add_title(slide, text):
    add_rect(slide, 0, 0, SLIDE_W, 1.15, NAVY)
    add_rect(slide, 0, 1.15, SLIDE_W, 0.06, TEAL)
    return add_text(slide, 0.6, 0.25, SLIDE_W - 1.2, 0.7, text, 30,
                    color=WHITE, bold=True, name="title")


def add_code(slide, left, top, width, height, code, size=16, name="code"):
    add_rect(slide, left, top, width, height, CODE_BG)
    return add_text(slide, left, top, width, height, code.splitlines(), size, rtl=False, name=name)


def add_table(slide, left, top, width, height, rows, size=16, *, widths=None, links=None, name="table"):
    """rows[0] is the header; column 0 is displayed on the right.

    Columns are placed in reverse instead of using the table rtl flag, which some
    viewers ignore. The lecture 5 deck does the same.
    widths are column widths in inches, and links maps (row, column) to a URL.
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
            _write(paragraph, value, size, WHITE if r == 0 else INK, r == 0, True)
            if url := (links or {}).get((r, len(row) - 1 - c)):
                paragraph.runs[0].hyperlink.address = url
    return frame
