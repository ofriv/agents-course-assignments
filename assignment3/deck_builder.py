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

import deck_kit as kit
from deck_checks import check_deck
from outline_schema import WORKSPACE, Issue, check_schema, load_brief, load_sources, validate_outline as find_issues

LEFT, WIDTH, TOP, BOTTOM = 0.6, 12.13, 1.45, 6.85
TOPIC_LABELS = {
    "opening": "פתיחה", "building_blocks": "רמה 1: אבני בניין", "orchestration": "רמה 2: תזמור",
    "agent": "רמה 3: סוכן", "harness": "רמה 4: מסגרת עבודה לסוכן",
    "comparison": "השוואה ובחירה", "process": "תהליך היצירה", "closing": "סיכום",
}
OUTPUT_LABELS = {"measured": "פלט שנמדד", "illustrative": "פלט להמחשה"}
RESULT_LABELS = (("outcome", "תוצאה"), ("limitation", "מגבלה"),
                 ("use_case", "מתי מתאים"), ("developer_responsibility", "באחריות המפתח"))


# --- Slide templates -----------------------------------------------------------------

def _title(page, spec, sources):
    kit.add_rect(page, 0, 0, kit.SLIDE_W, kit.SLIDE_H, kit.NAVY)
    kit.add_rect(page, LEFT + WIDTH - 2.5, 4.15, 2.5, 0.06, kit.TEAL)
    kit.add_text(page, LEFT, 2.3, WIDTH, 1.7, spec.title, 42, color=kit.WHITE, bold=True, name="title", middle=True)
    kit.add_text(page, LEFT, 4.4, WIDTH, 1.0, spec.subtitle, 24, color=kit.WHITE, name="subtitle")


def _bullets(page, spec, sources):
    step = min((BOTTOM - TOP) / len(spec.bullets), 1.25)
    for i, line in enumerate(spec.bullets):
        top = TOP + i * step
        kit.add_rect(page, LEFT, top, WIDTH, step - 0.12, kit.CODE_BG)
        kit.add_rect(page, LEFT + WIDTH - 0.09, top, 0.09, step - 0.12, kit.TEAL)
        kit.add_text(page, LEFT, top, WIDTH - 0.2, step - 0.12, line, 22, name=f"bullet {i + 1}", middle=True)


def _code(page, spec, sources):
    label = 1.75
    kit.add_code(page, LEFT, TOP - 0.05, WIDTH, 3.85, spec.code.strip("\n"))

    def row(top, height, title, value, name):
        kit.add_text(page, LEFT + WIDTH - label, top, label, height, title, 16, color=kit.TEAL, bold=True,
                     name=f"{name} label", middle=True)
        lines = value.strip("\n").split("\n")
        if re.search("[א-ת]", value):
            kit.add_rect(page, LEFT, top, WIDTH - label, height, kit.CODE_BG)
            kit.add_text(page, LEFT, top, WIDTH - label, height, lines, 16, name=name, middle=True, tight=True)
        else:
            kit.add_code(page, LEFT, top, WIDTH - label, height, value.strip("\n"), 14, name=f"code {name}")

    row(5.3, 0.4, "קלט", spec.input, "input")
    row(5.8, 0.95, OUTPUT_LABELS[spec.output_kind], spec.expected_output, "output")


def _result(page, spec, sources):
    gap = 0.25
    width, height = (WIDTH - gap) / 2, (BOTTOM - TOP - gap) / 2
    for i, (field, label) in enumerate(RESULT_LABELS):
        left = LEFT + (1 - i % 2) * (width + gap)  # The first card is on the right.
        top = TOP + (i // 2) * (height + gap)
        kit.add_rect(page, left, top, width, height, kit.CODE_BG)
        kit.add_rect(page, left, top, width, 0.06, kit.TEAL)
        kit.add_text(page, left, top + 0.15, width, 0.45, label, 18, color=kit.TEAL, bold=True, name=f"{field} label")
        kit.add_text(page, left, top + 0.65, width, height - 0.75, getattr(spec, field), 20, name=field)


def _table(page, spec, sources):
    height = min(0.88 * len(spec.rows), BOTTOM - TOP)
    kit.add_table(page, LEFT, TOP, WIDTH, height, spec.rows, 18 if len(spec.rows[0]) < 4 else 16)


def _diagram(page, spec, sources):
    columns, gap, height = (4, 0.5, 2.1) if len(spec.steps) == 4 else (3, 0.65, 2.1)
    width = (WIDTH - gap * (columns - 1)) / columns
    rows = -(-len(spec.steps) // columns)
    first_top = TOP + (BOTTOM - TOP - rows * height - (rows - 1) * 0.6) / 2
    for i, step in enumerate(spec.steps):
        column = i % columns
        left = LEFT + (columns - 1 - column) * (width + gap)  # Steps run right to left.
        top = first_top + (i // columns) * (height + 0.6)
        kit.add_rect(page, left, top, width, height, kit.CODE_BG)
        kit.add_rect(page, left, top, width, 0.8, kit.NAVY)
        kit.add_text(page, left, top, width, 0.8, f"{i + 1}. {step.label}", 18, color=kit.WHITE, bold=True,
                     name=f"step {i + 1}", middle=True)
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
    page = prs.slides.add_slide(prs.slide_layouts[6])
    page._element.cSld.set("name", spec.id)
    if spec.kind != "title":
        kit.add_title(page, spec.title)
    TEMPLATES[spec.kind](page, spec, used_sources)
    if spec.kind != "title":
        numbers = [i for i, s in enumerate(used_sources, 1) if s["id"] in spec.source_ids]
        kit.add_text(page, LEFT + 4, 6.98, WIDTH - 4, 0.35,
                     f"{TOPIC_LABELS[spec.topic]}  |  מקורות: {', '.join(map(str, numbers))}", 12, name="footer")
        kit.add_text(page, LEFT, 6.95, 0.6, 0.4, str(number), 16, name="page number")
    if spec.notes:
        kit.write_notes(page, spec.notes)
    return page


def build_presentation(slides, sources):
    """Create a single Presentation that holds every slide."""
    cited = {source_id for spec in slides for source_id in spec.source_ids}
    used = [source for source in sources if source["id"] in cited]
    prs = kit.new_presentation()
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
    build_presentation(slides, sources).save(target)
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
