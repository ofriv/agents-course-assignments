"""The brief and outline contracts, plus deterministic checks that run before building.

Every problem is reported as an Issue(check, slide_id, message) so that the agent can
fix exactly the slide that failed. The limits are mirrored for the agent in
workspace/skills/four-levels-he-deck/references/outline-contract.md.
"""

import ast
import json
import os
import re
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Annotated, Literal, Union

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, TypeAdapter, ValidationError, model_validator

WORKSPACE = Path(__file__).resolve().parent / "workspace"
CATALOG = WORKSPACE / "skills/four-levels-he-deck/assets/course_catalog.py"
CATALOG_ID = "course_catalog"

# What fits the slide templates at the fixed font sizes in deck_kit.py.
MAX_TITLE, MAX_SUBTITLE, MAX_BULLET, MAX_RESULT = 55, 90, 95, 150
MAX_CODE_LINES, MAX_CODE_WIDTH = 14, 78
MAX_OUTPUT_LINES, MAX_OUTPUT_WIDTH = 3, 85
MAX_CELL, MAX_LABEL, MAX_DETAIL, MAX_SOURCES_NOTE = 45, 24, 45, 100
MIN_NOTES, MAX_NOTES = 20, 60
MAX_HIGHLIGHT = 3
# A flow diagram shares its slide with the bullets, so both are shorter there.
MAX_FLOW_BULLETS, MAX_FLOW_BULLET = 4, 75
MAX_FLOW_ROWS, MAX_EDGE = 4, 14
NODE_LABEL = {1: 18, 2: 15, 3: 13}  # Nodes in the row: longest label.

LEVELS = ("building_blocks", "orchestration", "agent", "harness")
LEVEL_KINDS = ("bullets", "code", "result")
LEVEL_API = {
    "building_blocks": ("ChatOpenAI", "@tool"),
    "orchestration": ("StateGraph",),
    "agent": ("create_agent",),
    "harness": ("create_deep_agent",),
}
SCENARIO_NAMES = ("course_lookup", "COURSE_DATA", "AI101", "DB201")

Topic = Literal["opening", "building_blocks", "orchestration", "agent", "harness",
                "comparison", "process", "closing"]


def text(limit):
    return Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=limit)]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


# --- Brief ---------------------------------------------------------------------------

class Audience(Strict):
    who: text(200)
    knows: text(200)
    new_to_them: text(200)


class SlideCount(Strict):
    min: int = Field(ge=20)
    max: int = Field(le=24)
    target: int

    @model_validator(mode="after")
    def ordered(self):
        if not self.min <= self.target <= self.max:
            raise ValueError("slide_count must satisfy min <= target <= max")
        return self


class Brief(Strict):
    topic: text(200)
    language: Literal["he"]
    audience: Audience
    goals: list[text(200)] = Field(min_length=3, max_length=5)
    scenario: text(400)
    slide_count: SlideCount
    allowed_sources: list[str] = Field(min_length=1)
    success_criteria: list[text(200)] = Field(min_length=1)
    agent_decides: text(300)
    if_blocked: text(300)


# --- Outline -------------------------------------------------------------------------

class SlideBase(Strict):
    id: Annotated[str, StringConstraints(pattern=r"^[a-z0-9]+(-[a-z0-9]+)*$", max_length=40)]
    title: text(MAX_TITLE)
    topic: Topic
    notes: str
    source_ids: list[str]


class TitleSlide(SlideBase):
    kind: Literal["title"]
    subtitle: text(MAX_SUBTITLE)


Slug = Annotated[str, StringConstraints(pattern=r"^[a-z0-9]+(-[a-z0-9]+)*$", max_length=40)]


class Node(Strict):
    id: Slug
    label: text(max(NODE_LABEL.values()))
    role: Literal["model", "code", "tool", "io"]


class Edge(Strict):
    source: str
    target: str
    label: Annotated[str, StringConstraints(strip_whitespace=True, max_length=MAX_EDGE)] = ""
    two_way: bool = False


class Flow(Strict):
    """A diagram as rows of nodes. Edges go one row down, or to the next node in the same row."""

    rows: list[Annotated[list[Node], Field(min_length=1, max_length=3)]] = Field(
        min_length=2, max_length=MAX_FLOW_ROWS)
    edges: list[Edge] = Field(min_length=1, max_length=8)

    @model_validator(mode="after")
    def drawable(self):
        place = {}
        for r, row in enumerate(self.rows):
            for c, node in enumerate(row):
                if node.id in place:
                    raise ValueError(f"node id '{node.id}' is used twice")
                if len(node.label) > NODE_LABEL[len(row)]:
                    raise ValueError(f"node label '{node.label}' is longer than {NODE_LABEL[len(row)]} characters, "
                                     f"the maximum in a row of {len(row)}")
                place[node.id] = r, c
        pairs = set()
        for edge in self.edges:
            name = f"edge {edge.source} -> {edge.target}"
            for end in (edge.source, edge.target):
                if end not in place:
                    raise ValueError(f"{name}: there is no node '{end}'")
            pair = frozenset((edge.source, edge.target))
            if pair in pairs:
                raise ValueError(f"{name}: this pair is already connected; use two_way for both directions")
            pairs.add(pair)
            (r1, c1), (r2, c2) = place[edge.source], place[edge.target]
            if (r2 - r1, c2 - c1) != (0, 1) and r2 - r1 != 1:
                raise ValueError(f"{name}: an edge must go one row down or to the next node in the same row")
            if edge.label and max(len(self.rows[r1]), len(self.rows[r2])) == 3:
                raise ValueError(f"{name}: there is no room for an edge label next to a row of 3 nodes")
        if alone := sorted(set(place) - set().union(*pairs)):
            raise ValueError(f"nodes without an edge: {', '.join(alone)}")
        return self


class BulletsSlide(SlideBase):
    kind: Literal["bullets"]
    bullets: list[text(MAX_BULLET)] = Field(min_length=2, max_length=5)
    flow: Flow | None = None

    @model_validator(mode="after")
    def room_for_flow(self):
        if self.flow:
            if len(self.bullets) > MAX_FLOW_BULLETS:
                raise ValueError(f"next to a flow there is room for {MAX_FLOW_BULLETS} bullets, not {len(self.bullets)}")
            if (longest := max(map(len, self.bullets))) > MAX_FLOW_BULLET:
                raise ValueError(f"next to a flow a bullet has at most {MAX_FLOW_BULLET} characters, not {longest}")
        return self


class CodeSlide(SlideBase):
    kind: Literal["code"]
    code: Annotated[str, StringConstraints(min_length=1)]
    highlight: list[int] = Field(min_length=1, max_length=MAX_HIGHLIGHT)
    depends_on: list[str]
    input: text(MAX_OUTPUT_WIDTH)
    expected_output: Annotated[str, StringConstraints(min_length=1)]
    output_kind: Literal["measured", "illustrative"]

    @model_validator(mode="after")
    def fits(self):
        for name, value, lines, width in (
            ("code", self.code, MAX_CODE_LINES, MAX_CODE_WIDTH),
            ("expected_output", self.expected_output, MAX_OUTPUT_LINES, MAX_OUTPUT_WIDTH),
        ):
            rows = value.strip("\n").split("\n")
            if len(rows) > lines:
                raise ValueError(f"{name} has {len(rows)} lines, maximum is {lines}")
            longest = max(map(len, rows))
            if longest > width:
                raise ValueError(f"{name} has a line of {longest} characters, maximum is {width}")
        rows = self.code.strip("\n").split("\n")
        for number in self.highlight:
            if not 1 <= number <= len(rows) or not rows[number - 1].strip():
                raise ValueError(f"highlight {number} is not a line with code; the code has {len(rows)} lines")
        return self


class ResultSlide(SlideBase):
    kind: Literal["result"]
    outcome: text(MAX_RESULT)
    limitation: text(MAX_RESULT)
    use_case: text(MAX_RESULT)
    developer_responsibility: text(MAX_RESULT)


class TableSlide(SlideBase):
    kind: Literal["table"]
    rows: list[Annotated[list[text(MAX_CELL)], Field(min_length=2, max_length=4)]] = Field(
        min_length=3, max_length=6)

    @model_validator(mode="after")
    def rectangular(self):
        if len({len(row) for row in self.rows}) != 1:
            raise ValueError("all table rows must have the same number of cells")
        return self


class Step(Strict):
    label: text(MAX_LABEL)
    detail: text(MAX_DETAIL)


class DiagramSlide(SlideBase):
    kind: Literal["diagram"]
    steps: list[Step] = Field(min_length=3, max_length=6)


class SourcesSlide(SlideBase):
    kind: Literal["sources"]
    note: text(MAX_SOURCES_NOTE)


Slide = Annotated[
    Union[TitleSlide, BulletsSlide, CodeSlide, ResultSlide, TableSlide, DiagramSlide, SourcesSlide],
    Field(discriminator="kind"),
]
SLIDE = TypeAdapter(Slide)


class Issue(Strict):
    check: Literal["schema", "coverage", "integrity", "code", "path", "file", "layout"]
    slide_id: str | None
    message: str


# --- Checks --------------------------------------------------------------------------

PLACEHOLDER = re.compile(r"\b(TODO|TBD|FIXME|XXX|(?i:lorem ipsum|placeholder))\b|להשלים|טקסט זמני")
MARKDOWN = re.compile(r"`|\*\*|^#+ ", re.M)
DIRECTION_MARKS = re.compile("[\u200e\u200f\u202a-\u202e\u2066-\u2069]")
HEBREW = re.compile("[א-ת]")
LATIN_SENTENCE_END = re.compile("[A-Za-z0-9)][?!]")


def _strings(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for item in value.values():
            yield from _strings(item)
    elif isinstance(value, list):
        for item in value:
            yield from _strings(item)


def check_schema(raw_slides):
    slides, issues = [], []
    for position, raw in enumerate(raw_slides, 1):
        slide_id = raw.get("id") if isinstance(raw, dict) else None
        label = slide_id if isinstance(slide_id, str) else f"slide #{position}"
        try:
            slides.append(SLIDE.validate_python(raw))
        except ValidationError as error:
            for detail in error.errors():
                # The first location is the discriminator (the slide kind).
                where = ".".join(map(str, detail["loc"][1:]))
                message = f"{where}: {detail['msg']}" if where else detail["msg"]
                issues.append(Issue(check="schema", slide_id=label, message=message))
    return slides, issues


def check_coverage(raw_slides, brief):
    """Works on raw slides, so an over-long line is not also reported as a missing level."""
    issues = []

    def add(message, slide_id=None):
        issues.append(Issue(check="coverage", slide_id=slide_id, message=message))

    raw_slides = [s for s in raw_slides if isinstance(s, dict)]
    count, limits = len(raw_slides), brief.slide_count
    if not limits.min <= count <= limits.max:
        add(f"the outline has {count} slides, expected {limits.min}-{limits.max}")

    ids = [str(s.get("id")) for s in raw_slides]
    for duplicate in sorted({i for i in ids if ids.count(i) > 1}):
        add("id is used by more than one slide", duplicate)

    pairs = [(s.get("topic"), s.get("kind")) for s in raw_slides]
    for level in LEVELS:
        kinds = [kind for topic, kind in pairs if topic == level]
        content = [kind for kind in kinds if kind != "title"]
        if len(content) < 3:
            add(f"level '{level}' has {len(content)} content slides, needs at least 3")
        for kind in LEVEL_KINDS:
            if kind not in kinds:
                add(f"level '{level}' has no '{kind}' slide")
        if "bullets" in kinds and not any(s.get("flow") for s in raw_slides if s.get("topic") == level):
            add(f"level '{level}' has no 'flow' diagram on its 'bullets' slide")
        level_text = "\n".join(t for s in raw_slides if s.get("topic") == level for t in _strings(s))
        for name in LEVEL_API[level] if kinds else ():
            if name not in level_text:
                add(f"level '{level}' never mentions its main API '{name}'")

    order = [topic for topic, _ in pairs if topic in LEVELS]
    if order != sorted(order, key=LEVELS.index):
        add("the four levels must appear in order: " + ", ".join(LEVELS))

    if pairs and pairs[0] != ("opening", "title"):
        add("the first slide must be topic 'opening', kind 'title'")
    if pairs and pairs[-1] != ("closing", "sources"):
        add("the last slide must be topic 'closing', kind 'sources'")
    for wanted, why in ((("opening", "bullets"), "learning goals"),
                        (("opening", "diagram"), "architecture diagram"),
                        (("comparison", "table"), "comparison table")):
        if wanted not in pairs:
            add(f"missing the {why}: topic '{wanted[0]}', kind '{wanted[1]}'")
    if "process" not in {topic for topic, _ in pairs}:
        add("missing the description of how the deck was created: topic 'process'")
    return issues


def check_integrity(slides, brief, sources):
    issues = []
    known = {source["id"] for source in sources}
    allowed = known & set(brief.allowed_sources)
    earlier_code = {CATALOG_ID}

    for slide in slides:
        def add(message, slide_id=slide.id):
            issues.append(Issue(check="integrity", slide_id=slide_id, message=message))

        for source_id in slide.source_ids:
            if source_id not in allowed:
                add(f"source '{source_id}' is not allowed; choose from {sorted(allowed)}")
        if slide.kind != "title":
            if not slide.source_ids:
                add("source_ids is empty")
            words = len(slide.notes.split())
            if not MIN_NOTES <= words <= MAX_NOTES:
                add(f"notes have {words} words, expected {MIN_NOTES}-{MAX_NOTES}")
            if "http" in slide.notes:
                add("notes must explain the slide; links belong in source_ids")
            if not HEBREW.search(slide.notes):
                add("notes must be in Hebrew")
        if not HEBREW.search(slide.title):
            add("title must contain Hebrew")

        data = slide.model_dump()
        code = data.pop("code", "")
        data.pop("expected_output", None)
        prose = "\n".join(_strings(data))
        if match := PLACEHOLDER.search(prose + "\n" + code):
            add(f"placeholder text left in the slide: '{match.group()}'")
        if match := MARKDOWN.search(prose):
            add(f"Markdown is shown literally on the slide, remove '{match.group().strip()}'")
        if DIRECTION_MARKS.search(prose + code):
            add("remove direction marks; the builder sets text direction")

        if slide.kind == "code":
            for field in ("input", "expected_output"):
                text = getattr(slide, field)
                if HEBREW.search(text) and LATIN_SENTENCE_END.search(text):
                    add(f"{field} mixes Hebrew with an English sentence, so its '?' or '!' moves to the wrong side; "
                        "use one language")
            for dependency in slide.depends_on:
                if dependency not in earlier_code:
                    add(f"depends_on '{dependency}' is not an earlier code slide or '{CATALOG_ID}'")
            if slide.topic in LEVELS and not any(n in code + slide.input for n in SCENARIO_NAMES):
                add(f"code must use the shared scenario: one of {', '.join(SCENARIO_NAMES)}")
            earlier_code.add(slide.id)
    return issues


# --- Running local examples ----------------------------------------------------------

SAFE_IMPORTS = {"langchain_core.tools", "langgraph.graph", "typing", "typing_extensions", "json"}
UNSAFE_NAMES = {"open", "exec", "eval", "compile", "input", "breakpoint", "globals", "locals",
                "vars", "getattr", "setattr", "delattr"}


def _unsafe(tree):
    """A narrow allowlist for model-written code. It reduces risk; it is not an OS sandbox."""
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            modules = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            modules = [node.module or "."]
        else:
            modules = []
        for module in modules:
            if module not in SAFE_IMPORTS:
                return f"import of '{module}' is not allowed in measured code"
        name = getattr(node, "id", None) or getattr(node, "attr", None)
        if isinstance(name, str) and (name.startswith("__") or
                                      (isinstance(node, ast.Name) and name in UNSAFE_NAMES)):
            return f"'{name}' is not allowed in measured code"
    return None


_RUNNER = """
import contextlib, io, json, sys
job = json.load(sys.stdin)
space = {"__name__": "example"}
with contextlib.redirect_stdout(io.StringIO()):
    for part in job["before"]:
        exec(compile(part, "<dependency>", "exec"), space)
exec(compile(job["code"], "<slide>", "exec"), space)
"""


def run_example(before, code, timeout=30):
    """Run code in a separate process without API keys. Returns (ok, output or error)."""
    env = {key: os.environ[key] for key in ("PATH", "SYSTEMROOT") if key in os.environ}
    env.update(PYTHONIOENCODING="utf-8", LANGSMITH_TRACING="false")
    with tempfile.TemporaryDirectory() as folder:
        try:
            done = subprocess.run([sys.executable, "-I", "-X", "utf8", "-c", _RUNNER], cwd=folder, env=env,
                                  input=json.dumps({"before": before, "code": code}),
                                  capture_output=True, text=True, encoding="utf-8", timeout=timeout)
        except subprocess.TimeoutExpired:
            return False, f"timed out after {timeout} seconds"
    if done.returncode:
        return False, (done.stderr.strip().splitlines() or ["unknown error"])[-1]
    return True, done.stdout.strip()


def check_code(slides):
    issues, trees = [], {}
    code_slides = {s.id: s for s in slides if s.kind == "code"}

    for slide in code_slides.values():
        if "\t" in slide.code:
            issues.append(Issue(check="code", slide_id=slide.id, message="indent with 4 spaces, not tabs"))
        try:
            trees[slide.id] = ast.parse(slide.code)
        except SyntaxError as error:
            issues.append(Issue(check="code", slide_id=slide.id,
                                message=f"invalid Python at line {error.lineno}: {error.msg}"))

    def dependencies(slide, seen):
        for name in slide.depends_on:
            if name not in seen:
                seen.append(name)
                if name in code_slides:
                    dependencies(code_slides[name], seen)
        return seen

    def measure(slide):
        needed = sorted((n for n in dependencies(slide, []) if n in order and n != slide.id), key=order.index)
        own = [n for n in needed if n != CATALOG_ID]
        if any(n not in trees for n in own):
            return None  # The broken dependency is already reported.
        for name in [*own, slide.id]:
            if problem := _unsafe(trees[name]):
                return problem
        before = [CATALOG.read_text("utf-8") if n == CATALOG_ID else code_slides[n].code for n in needed]
        ok, output = run_example(before, slide.code)
        if not ok:
            return f"measured code failed to run: {output}"
        if output != slide.expected_output.strip():
            return f"measured output is {output!r}, but expected_output is {slide.expected_output!r}"
        return None

    order = [CATALOG_ID, *code_slides]
    measured = [s for s in code_slides.values() if s.output_kind == "measured" and s.id in trees]
    with ThreadPoolExecutor(max_workers=3) as pool:
        for slide, problem in zip(measured, pool.map(measure, measured)):
            if problem:
                issues.append(Issue(check="code", slide_id=slide.id, message=problem))
    return issues


def load_brief(path=WORKSPACE / "brief.json"):
    return Brief.model_validate_json(Path(path).read_text("utf-8"))


def load_sources(path=WORKSPACE / "sources.json"):
    return json.loads(Path(path).read_text("utf-8"))


def validate_outline(outline, brief, sources):
    """Return every issue found in a parsed outline. An empty list means it is ready to build."""
    if not isinstance(outline, dict) or set(outline) != {"title", "slides"} \
            or not isinstance(outline["title"], str) or not isinstance(outline["slides"], list):
        return [Issue(check="schema", slide_id=None,
                      message='expected {"title": str, "slides": [...]} and no other fields')]
    slides, issues = check_schema(outline["slides"])
    issues += check_coverage(outline["slides"], brief)
    issues += check_integrity(slides, brief, sources)
    issues += check_code(slides)
    return issues
