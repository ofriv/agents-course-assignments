"""Deterministic checks on the saved PPTX file. Nothing here trusts what the builder reported.

    python deck_checks.py final/four_levels.pptx final/outline.json        # no model
"""

import json
import math
import re
import sys
from pathlib import Path

from pptx import Presentation

from deck_kit import CODE_FONT, HEBREW_FONT, LRM
from outline_schema import Issue, check_schema, load_brief, load_sources, validate_outline

HEBREW = re.compile("[א-ת]")
EMU_PER_PT = 12700
# Minimum font sizes in points, decided before the first full run.
MIN_SIZE = {"title": 28, "code": 14, "footer": 14, "sources": 14, "edge": 14, "legend": 14}
MIN_BODY_SIZE = 16
# Average glyph width and line height, relative to the font size. Slightly pessimistic for Arial.
GLYPH = {CODE_FONT: 0.6, HEBREW_FONT: 0.52}
LINE_HEIGHT = 1.2


CENTERED = {"node", "edge", "number"}  # Text inside diagrams and number chips.


def _group(name):
    first = name.split(" ")[0]
    return first if first in {"code", "legend"} | CENTERED else name


def _text_areas(shape):
    """Yield (text frame, width in points, height in points or None) for boxes and table cells."""
    if shape.has_text_frame and shape.text_frame.text.strip():
        yield shape.text_frame, shape.width / EMU_PER_PT, shape.height / EMU_PER_PT
    elif getattr(shape, "has_table", False) and shape.has_table:
        for row in shape.table.rows:
            for cell, column in zip(row.cells, shape.table.columns):
                yield cell.text_frame, column.width / EMU_PER_PT, None


def _needed_height(frame, width):
    """Estimate the height of wrapped text in points."""
    usable = width - (frame.margin_left + frame.margin_right) / EMU_PER_PT
    total = (frame.margin_top + frame.margin_bottom) / EMU_PER_PT
    size = 16
    for paragraph in frame.paragraphs:
        length = 0
        for run in paragraph.runs:
            size = run.font.size.pt
            length += len(run.text.replace(LRM, "")) * size * GLYPH.get(run.font.name, 0.6)
        total += max(1, math.ceil(length / usable)) * size * LINE_HEIGHT
        total += paragraph.space_before.pt if paragraph.space_before else 0
    return total


def _table_height(table):
    total = 0
    for row in table.rows:
        needed = max(_needed_height(cell.text_frame, column.width / EMU_PER_PT)
                     for cell, column in zip(row.cells, table.columns))
        total += max(needed, row.height / EMU_PER_PT)
    return total


def _check_text(frame, name):
    code, minimum = _group(name) == "code", MIN_SIZE.get(_group(name), MIN_BODY_SIZE)
    for paragraph in frame.paragraphs:
        if not paragraph.text.strip():
            continue
        props = paragraph._p.pPr
        direction = (props.get("rtl"), props.get("algn")) if props is not None else (None, None)
        if code and direction != ("0", "l"):
            yield f"'{name}' must be left to right"
        wanted = "ctr" if _group(name) in CENTERED else "r"
        if not code and direction != ("1", wanted):
            yield f"'{name}' must be right to left and {'centered' if wanted == 'ctr' else 'right aligned'}"
        for run in paragraph.runs:
            if run.font.name != (CODE_FONT if code else HEBREW_FONT):
                yield f"'{name}' uses font {run.font.name}"
            if run.font.size is None or run.font.size.pt < minimum:
                yield f"'{name}' has text smaller than {minimum}pt"


def check_layout(page, slide_id, slide_width, slide_height):
    messages = []
    for shape in page.shapes:
        height = shape.height
        if getattr(shape, "has_table", False) and shape.has_table:
            height = max(height, int(_table_height(shape.table) * EMU_PER_PT))
        if shape.left < 0 or shape.top < 0 or shape.left + shape.width > slide_width + 1 \
                or shape.top + height > slide_height + 1:
            messages.append(f"'{shape.name}' extends beyond the slide")
        for frame, width, available in _text_areas(shape):
            messages += _check_text(frame, shape.name)
            if available and (needed := _needed_height(frame, width)) > available + 1:
                messages.append(f"'{shape.name}' needs about {needed:.0f}pt of height but has {available:.0f}pt; "
                                "shorten or split the text")
    return [Issue(check="layout", slide_id=slide_id, message=m) for m in dict.fromkeys(messages)]


def check_deck(path, slides):
    """Reopen the file and compare it with the outline. Returns (slide count, issues)."""
    if not path.is_file():
        return 0, [Issue(check="file", slide_id=None, message="the file was not created")]
    try:
        prs = Presentation(str(path))
    except Exception as error:  # Any failure to open means that the file is unusable.
        return 0, [Issue(check="file", slide_id=None, message=f"the file does not open: {error}")]

    pages, issues = list(prs.slides), []
    if len(pages) != len(slides):
        issues.append(Issue(check="file", slide_id=None,
                            message=f"the file has {len(pages)} slides, the outline has {len(slides)}"))
    for page, spec in zip(pages, slides):
        # A real title placeholder is what the outline view and screen readers use.
        title = page.shapes.title.text_frame.text if page.shapes.title is not None else ""
        if title.replace(LRM, "") != spec.title:
            issues.append(Issue(check="file", slide_id=spec.id, message=f"title in the file is {title!r}"))
        notes = page.notes_slide.notes_text_frame.text if page.has_notes_slide else ""
        if notes.replace(LRM, "").strip() != spec.notes.strip():
            issues.append(Issue(check="file", slide_id=spec.id, message="speaker notes were not written correctly"))
        issues += check_layout(page, spec.id, prs.slide_width, prs.slide_height)
    return len(pages), issues


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit("usage: python deck_checks.py <deck>.pptx <outline>.json")
    outline = json.loads(Path(sys.argv[2]).read_text("utf-8"))
    found = validate_outline(outline, load_brief(), load_sources())  # Also runs the 'measured' examples.
    total = 0
    if not found:
        total, found = check_deck(Path(sys.argv[1]), check_schema(outline["slides"])[0])
    print(json.dumps({"status": "failed" if found else "ok", "slide_count": total,
                      "issues": [issue.model_dump() for issue in found]}, ensure_ascii=False, indent=2))
    sys.exit(bool(found))
