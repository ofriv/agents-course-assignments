"""Build one complete PPTX from a validated outline, then reopen and check it.

Used in two ways: as LangChain tools for the Deep Agent (see TOOLS), and locally
without a model:  python deck_builder.py /runs/<run>/outline.json deck.pptx
"""

import json
import re
import sys
from pathlib import Path
from urllib.parse import urlsplit

from langchain_core.tools import tool

from pptx.enum.shapes import MSO_SHAPE

import deck_kit as kit
from deck_checks import check_deck
from outline_schema import LEVELS, WORKSPACE, Issue, check_schema, load_brief, load_sources, validate_outline as find_issues

LEFT, WIDTH, TOP, BOTTOM = kit.MARGIN, 12.13, 1.45, 6.85
EMU_PER_INCH = 914400
TOPIC_LABELS = {
    "opening": "פתיחה", "building_blocks": "רמה 1: אבני בניין", "orchestration": "רמה 2: תזמור",
    "agent": "רמה 3: סוכן", "harness": "רמה 4: מסגרת עבודה לסוכן",
    "comparison": "השוואה ובחירה", "process": "תהליך היצירה", "closing": "סיכום",
}
OUTPUT_LABELS = {"measured": "פלט שנמדד", "illustrative": "פלט להמחשה"}
RESULT_LABELS = (("outcome", "תוצאה"), ("limitation", "מגבלה"),
                 ("use_case", "מתי מתאים"), ("developer_responsibility", "באחריות המפתח"))


# --- Slide templates -----------------------------------------------------------------

def _accent(spec):
    return kit.LEVEL_COLORS[LEVELS.index(spec.topic)] if spec.topic in LEVELS else kit.TEAL


def _level_strip(page, spec):
    """The line under the title. On level slides it has four parts, and the current level is colored."""
    if spec.topic not in LEVELS:
        return kit.add_rect(page, 0, kit.BAR_H, kit.SLIDE_W, 0.08, kit.TEAL)
    width = kit.SLIDE_W / len(LEVELS)
    for i, color in enumerate(kit.LEVEL_COLORS):
        current = LEVELS[i] == spec.topic
        kit.add_rect(page, kit.SLIDE_W - (i + 1) * width + 0.03, kit.BAR_H, width - 0.06, 0.12,
                     color if current else kit.MUTED)


def _title(page, spec, sources):
    kit.add_subtitle(page, spec.subtitle)
    width = 1.3
    for i, color in enumerate(kit.LEVEL_COLORS):  # One bar per level, from right to left.
        kit.add_rect(page, LEFT + WIDTH - 0.1 - (i + 1) * width - i * 0.1, 3.9, width, 0.1, kit.tint(color, 0.35))


def _bullets(page, spec, sources):
    if spec.flow:
        return _bullets_with_flow(page, spec)
    step = min((BOTTOM - TOP) / len(spec.bullets), 1.25)
    numbered, chip = spec.topic == "opening", 0.5
    for i, line in enumerate(spec.bullets):
        top = TOP + i * step
        if numbered:
            kit.add_label(page, MSO_SHAPE.OVAL, LEFT + WIDTH - chip, top + (step - chip) / 2, chip, chip, str(i + 1),
                          18, kit.WHITE, fill=kit.TEAL, name=f"number {i + 1}")
        else:
            kit.add_rect(page, LEFT + WIDTH - 0.3, top + step / 2 - 0.08, 0.16, 0.16, kit.TEAL)
        kit.add_text(page, LEFT, top, WIDTH - 0.7, step, line, 24, name=f"bullet {i + 1}", middle=True)
        if i:
            kit.add_rect(page, LEFT, top, WIDTH, 0.015, kit.MUTED)


FLOW_WIDTH = 6.2
NODE_WIDTH = {1: 2.6, 2: 2.1, 3: 1.8}
ROLE_LABELS = {"model": "המודל מחליט", "code": "הקוד שלנו", "tool": "כלי או רכיב", "io": "קלט, פלט"}


def _bullets_with_flow(page, spec):
    """The mechanism on the right, and a diagram of it on the left."""
    left, width = LEFT + FLOW_WIDTH + 0.35, WIDTH - FLOW_WIDTH - 0.35
    step, accent = min((BOTTOM - TOP) / len(spec.bullets), 1.4), _accent(spec)
    top = TOP + (BOTTOM - TOP - step * len(spec.bullets)) / 2
    for i, line in enumerate(spec.bullets):
        y = top + i * step
        kit.add_rect(page, LEFT + WIDTH - 0.07, y + 0.12, 0.07, step - 0.24, accent)
        kit.add_text(page, left, y, width - 0.15, step, line, 20, name=f"bullet {i + 1}", middle=True)
    _flow(page, spec.flow, accent)


def _flow(page, flow, accent):
    legend, height, pad = 0.55, 0.62, 0.2
    panel = kit.add_rect(page, LEFT, TOP, FLOW_WIDTH, BOTTOM - TOP, kit.CODE_BG)
    labels = {node.id: node.label for row in flow.rows for node in row}
    panel._element.nvSpPr.cNvPr.set("descr", "; ".join(  # Alternative text for screen readers.
        f"{labels[e.source]} {'<->' if e.two_way else '->'} {labels[e.target]}" + (f" ({e.label})" if e.label else "")
        for e in flow.edges))
    styles = {"model": (accent, None, kit.WHITE), "code": (kit.NAVY, None, kit.WHITE),
              "tool": (kit.WHITE, accent, kit.INK), "io": (kit.WHITE, kit.GRAY, kit.INK)}

    def label(role, *box, text, size, name):
        fill, line, color = styles[role]
        kind = MSO_SHAPE.ROUNDED_RECTANGLE if role == "io" else MSO_SHAPE.RECTANGLE
        return kit.add_label(page, kind, *box, text, size, color, fill=fill, line=line, name=name)

    room = BOTTOM - TOP - legend
    pitch = min(room / len(flow.rows), 1.7)
    first = TOP + (room - pitch * len(flow.rows)) / 2 + (pitch - height) / 2
    shapes = {}
    for r, row in enumerate(flow.rows):
        width = NODE_WIDTH[len(row)]
        spread = (FLOW_WIDTH - 2 * pad - width) / max(1, len(row) - 1)
        for c, node in enumerate(row):  # The first node is on the right.
            left = LEFT + (FLOW_WIDTH - width) / 2 if len(row) == 1 else LEFT + FLOW_WIDTH - pad - width - c * spread
            shapes[node.id] = label(node.role, left, first + r * pitch, width, height, text=node.label, size=16,
                                    name=f"node {node.id}")
    row_of = {node.id: r for r, row in enumerate(flow.rows) for node in row}
    for edge in flow.edges:
        source, target = shapes[edge.source], shapes[edge.target]
        beside = row_of[edge.source] == row_of[edge.target]
        kit.connect(page, source, target, beside=beside, two_way=edge.two_way)
        if edge.label:
            x = (source.left + source.width / 2 + target.left + target.width / 2) / 2 / EMU_PER_INCH
            y = (source.top + target.top + source.height) / 2 / EMU_PER_INCH
            # Beside: above the arrow, in the gap between the nodes. Below: on the arrow itself.
            box = kit.add_text(page, x - 0.8, y - (0.36 if beside else 0.17), 1.6, 0.34, edge.label, 14,
                               color=kit.INK, name=f"edge {edge.source} {edge.target}", middle=True, center=True)
            box.text_frame.margin_top = box.text_frame.margin_bottom = 0
            box.text_frame.margin_left = box.text_frame.margin_right = 0
            if not beside:
                fit = min(1.6, len(edge.label) * 14 * 0.56 / 72 + 0.12)  # Hide only the line behind the text.
                box.left, box.width = kit.Inches(x - fit / 2), kit.Inches(fit)
                box.fill.solid()
                box.fill.fore_color.rgb = kit.CODE_BG

    roles = [role for role in ROLE_LABELS if any(n.role == role for row in flow.rows for n in row)]
    right = LEFT + FLOW_WIDTH - pad
    for role in roles:
        width = 0.22 + 0.2 + len(ROLE_LABELS[role]) * 14 * 0.53 / 72
        fill, line, _ = styles[role]
        kit.add_shape(page, MSO_SHAPE.RECTANGLE, right - 0.2, BOTTOM - 0.37, 0.2, 0.2, fill, line=line)
        kit.add_text(page, right - width, BOTTOM - 0.45, width - 0.22, 0.36, ROLE_LABELS[role], 14, color=kit.GRAY,
                     name=f"legend {role}", middle=True)
        right -= width + 0.08


def _code(page, spec, sources):
    label, accent, code = 1.75, _accent(spec), spec.code.strip("\n")
    size = 18 if code.count("\n") < 12 else 16
    kit.add_code(page, LEFT, TOP, WIDTH, 3.85, code, size, highlight=spec.highlight, accent=accent)

    def row(top, height, title, value, name):
        kit.add_text(page, LEFT + WIDTH - label, top, label, height, title, 16, color=accent, bold=True,
                     name=f"{name} label", middle=True)
        value = value.strip("\n")
        if re.search("[א-ת]", value):
            kit.add_rect(page, LEFT, top, WIDTH - label, height, kit.CODE_BG)
            kit.add_text(page, LEFT, top, WIDTH - label, height, value.split("\n"), 16, name=name, middle=True, tight=True)
        else:
            kit.add_code(page, LEFT, top, WIDTH - label, height, value, 14, name=f"code {name}", python=False, middle=True)

    row(5.4, 0.42, "קלט", spec.input, "input")
    row(5.92, 0.93, OUTPUT_LABELS[spec.output_kind], spec.expected_output, "output")


def _result(page, spec, sources):
    """The outcome across the slide, and three cards below it."""
    accent, gap, banner = _accent(spec), 0.25, 1.85
    kit.add_rect(page, LEFT, TOP, WIDTH, banner, kit.tint(accent, 0.88))
    kit.add_rect(page, LEFT + WIDTH - 0.1, TOP, 0.1, banner, accent)
    (field, label), *cards = RESULT_LABELS
    kit.add_text(page, LEFT, TOP + 0.1, WIDTH - 0.2, 0.42, label, 18, color=accent, bold=True, name=f"{field} label")
    kit.add_text(page, LEFT, TOP + 0.5, WIDTH - 0.2, banner - 0.6, spec.outcome,
                 26 if len(spec.outcome) <= 105 else 22, name=field)
    size = 24 if max(len(getattr(spec, name)) for name, _ in cards) <= 80 else 20  # Short text is shown larger.
    width, top = (WIDTH - 2 * gap) / 3, TOP + banner + gap
    for i, (field, label) in enumerate(cards):
        left = LEFT + (2 - i) * (width + gap)  # The first card is on the right.
        kit.add_rect(page, left, top, width, BOTTOM - top, kit.CODE_BG)
        kit.add_rect(page, left, top, width, 0.07, accent)
        kit.add_text(page, left, top + 0.17, width, 0.45, label, 18, color=accent, bold=True, name=f"{field} label")
        kit.add_text(page, left, top + 0.65, width, BOTTOM - top - 0.7, getattr(spec, field), size, name=field)


def _table(page, spec, sources):
    height = min(0.88 * len(spec.rows), BOTTOM - TOP)
    kit.add_table(page, LEFT, TOP, WIDTH, height, spec.rows, 18 if len(spec.rows[0]) < 4 else 16, accent=kit.TEAL)


def _diagram(page, spec, sources):
    # Four steps in the opening are the four levels, so they get the level colors.
    colors = kit.LEVEL_COLORS if spec.topic == "opening" and len(spec.steps) == 4 else [kit.NAVY] * len(spec.steps)
    columns, gap, height = (4, 0.5, 2.1) if len(spec.steps) == 4 else (3, 0.65, 2.1)
    width = (WIDTH - gap * (columns - 1)) / columns
    rows = -(-len(spec.steps) // columns)
    first_top = TOP + (BOTTOM - TOP - rows * height - (rows - 1) * 0.6) / 2
    for i, step in enumerate(spec.steps):
        column = i % columns
        left = LEFT + (columns - 1 - column) * (width + gap)  # Steps run right to left.
        top = first_top + (i // columns) * (height + 0.6)
        kit.add_rect(page, left, top, width, height, kit.CODE_BG)
        kit.add_rect(page, left, top, width, 0.8, colors[i])
        kit.add_text(page, left, top, width, 0.8, step.label, 18, color=kit.WHITE, bold=True,
                     name=f"step {i + 1}", middle=True)
        kit.add_label(page, MSO_SHAPE.OVAL, left + width - 0.36, top - 0.26, 0.48, 0.48, str(i + 1), 16, colors[i],
                      fill=kit.WHITE, line=colors[i], name=f"number {i + 1}")
        kit.add_text(page, left, top + 0.85, width, height - 0.9, step.detail, 18, name=f"detail {i + 1}")
        if column < columns - 1 and i < len(spec.steps) - 1:
            kit.add_arrow_left(page, left - gap + 0.08, top + height / 2 - 0.18, gap - 0.16, 0.36)


def _sources(page, spec, sources):
    kit.add_text(page, LEFT, TOP - 0.1, WIDTH, 0.45, spec.note, 16, name="note")
    rows, links = [["#", "מקור", "קישור"]], {}
    for number, source in enumerate(sources, 1):
        url = source.get("url")
        parts = urlsplit(url or "")
        tail = parts.path.rstrip("/").rsplit("/", 1)[-1]
        rows.append([str(number), source["title"], f"{parts.netloc} / {tail}" if url else "חומר הקורס"])
        if url:
            links[number, 2] = url
    kit.add_table(page, LEFT, TOP + 0.4, WIDTH, 0.35 * len(rows), rows, 14,
                  widths=[0.6, 6.93, 4.6], links=links, name="sources")


TEMPLATES = {"title": _title, "bullets": _bullets, "code": _code, "result": _result,
             "table": _table, "diagram": _diagram, "sources": _sources}


def add_slide(prs, spec, number, used_sources):
    """Add one slide to an existing presentation. Never creates or saves a file."""
    page = kit.add_page(prs, kit.COVER if spec.kind == "title" else kit.CONTENT)
    page._element.cSld.set("name", spec.id)
    kit.add_title(page, spec.title, 42 if spec.kind == "title" else 30)
    if spec.kind != "title":
        _level_strip(page, spec)
    TEMPLATES[spec.kind](page, spec, used_sources)
    if spec.kind != "title":
        numbers = [i for i, s in enumerate(used_sources, 1) if s["id"] in spec.source_ids]
        kit.add_text(page, LEFT + 3, 6.95, WIDTH - 3, 0.4,
                     f"{TOPIC_LABELS[spec.topic]}  |  מקורות: {', '.join(map(str, numbers))}", 14, color=kit.GRAY,
                     name="footer")
        kit.write_page_number(page, LEFT, 6.93, 0.55, 0.42, number)
    if spec.notes:
        kit.write_notes(page, spec.notes)
    return page


def build_presentation(slides, sources, title=""):
    """Create a single Presentation that holds every slide."""
    cited = {source_id for spec in slides for source_id in spec.source_ids}
    used = [source for source in sources if source["id"] in cited]
    prs = kit.new_presentation(title)
    for number, spec in enumerate(slides, 1):
        add_slide(prs, spec, number, used)
    return prs


# --- Path rules ----------------------------------------------------------------------

class PathError(ValueError):
    pass


def resolve_spec(spec_path, workspace):
    """Map a virtual path such as /runs/r1/outline.json to a real file inside runs/."""
    runs = (workspace / "runs").resolve()
    if "\\" in spec_path or ".." in spec_path.split("/"):
        raise PathError(f"spec_path must not contain '..' or backslashes: {spec_path!r}")
    path = (workspace / spec_path.lstrip("/")).resolve()  # Also follows symlinks.
    if not path.is_relative_to(runs) or path.parent == runs:
        raise PathError(f"spec_path must be inside /runs/<run>/: {spec_path!r}")
    if path.suffix != ".json" or not path.is_file():
        raise PathError(f"spec_path is not an existing .json file: {spec_path!r}")
    return path


def resolve_output(output_name, folder):
    """Accept a bare file name only, and never overwrite an earlier result."""
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,80}\.pptx", output_name) or ".." in output_name:
        raise PathError(f"output_name must be a plain file name ending in .pptx: {output_name!r}")
    path = (folder / output_name).resolve()
    if path.parent != folder.resolve():
        raise PathError(f"output_name leaves the run folder: {output_name!r}")
    if path.exists():
        raise PathError(f"{output_name!r} already exists; use a new name for every build")
    return path


# --- Build ---------------------------------------------------------------------------

def _report(status, issues, path=None, slide_count=0, expected=0):
    return {"status": status, "path": path, "slide_count": slide_count, "expected_slide_count": expected,
            "issues": [issue.model_dump() for issue in issues]}


def _load(spec_path, workspace):
    path = resolve_spec(spec_path, workspace)
    try:
        return path, json.loads(path.read_text("utf-8"))
    except (json.JSONDecodeError, UnicodeDecodeError) as error:
        raise PathError(f"{spec_path!r} is not valid JSON: {error}") from error


def validate_file(spec_path, workspace=WORKSPACE):
    try:
        _, outline = _load(spec_path, workspace)
    except PathError as error:
        return _report("failed", [Issue(check="path", slide_id=None, message=str(error))])
    issues = find_issues(outline, load_brief(), load_sources())
    count = len(outline["slides"]) if isinstance(outline, dict) and isinstance(outline.get("slides"), list) else 0
    return _report("failed" if issues else "ok", issues, slide_count=count, expected=count)


def build_file(spec_path, output_name, workspace=WORKSPACE):
    """Validate, build once, save once, reopen and check. 'ok' means the saved file passed."""
    workspace = Path(workspace).resolve()
    try:
        spec, outline = _load(spec_path, workspace)
        target = resolve_output(output_name, spec.parent)
    except PathError as error:
        return _report("failed", [Issue(check="path", slide_id=None, message=str(error))])

    sources = load_sources()
    if issues := find_issues(outline, load_brief(), sources):
        return _report("failed", issues)

    slides, _ = check_schema(outline["slides"])
    build_presentation(slides, sources, outline["title"]).save(target)
    # The outline may be edited later, so keep the exact spec next to its deck.
    target.with_suffix(".spec.json").write_text(json.dumps(outline, ensure_ascii=False, indent=2), "utf-8")

    count, issues = check_deck(target, slides)
    return _report("failed" if issues else "ok", issues, "/" + target.relative_to(workspace).as_posix(),
                   count, len(slides))


def make_tools(workspace=WORKSPACE):
    @tool
    def validate_outline(spec_path: str) -> dict:
        """Check an outline JSON file before building. Returns status and a list of issues to fix.

        spec_path: virtual path of the outline, for example /runs/<run>/outline.json.
        """
        return validate_file(spec_path, workspace)

    @tool
    def build_deck(spec_path: str, output_name: str) -> dict:
        """Build one complete PowerPoint deck from an outline JSON file and check the saved file.

        spec_path: virtual path of the outline, for example /runs/<run>/outline.json.
        output_name: a new plain file name ending in .pptx. It is saved next to the outline.
        Only status "ok" means that the deck was created and passed every check.
        """
        return build_file(spec_path, output_name, workspace)

    return [validate_outline, build_deck]


TOOLS = validate_outline, build_deck = make_tools()


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit("usage: python deck_builder.py /runs/<run>/outline.json <new-name>.pptx")
    result = build_file(*sys.argv[1:])
    print(json.dumps(result, ensure_ascii=False, indent=2))
    sys.exit(result["status"] != "ok")
