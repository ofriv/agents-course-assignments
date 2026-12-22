"""Three deliberate failures: what the checks find, what happens to the file, and the recheck after a fix.

    python failure_demos.py [outline.json]        # no model and no API key

The demos work on copies in a temporary workspace, so real runs are never touched.
"""

import copy
import json
import sys
import tempfile
from pathlib import Path

from pptx import Presentation

from deck_builder import make_tools
from deck_checks import check_deck
from outline_schema import check_schema

ROOT = Path(__file__).resolve().parent
REPORT = ROOT / "reports" / "failure_demos.json"


class Sandbox:
    def __init__(self, folder):
        self.workspace = Path(folder).resolve()
        _, self.build_deck = make_tools(self.workspace)

    def build(self, name, outline, output_name="deck.pptx"):
        """Call the real tool, exactly as the agent does. Returns (result, .pptx files that now exist)."""
        folder = self.workspace / "runs" / name
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "outline.json").write_text(json.dumps(outline, ensure_ascii=False), "utf-8")
        result = self.build_deck.invoke({"spec_path": f"/runs/{name}/outline.json", "output_name": output_name})
        return result, self.files()

    def files(self):
        return sorted(p.relative_to(self.workspace).as_posix() for p in self.workspace.rglob("*.pptx"))


def missing_level(sandbox, outline):
    broken = copy.deepcopy(outline)
    broken["slides"] = [s for s in broken["slides"] if s["topic"] != "harness"]
    found, files = sandbox.build("missing-level", broken)
    fixed, _ = sandbox.build("missing-level-fixed", outline)
    return {"failure": "missing level", "input": "all 'harness' slides were removed from the outline",
            "found": found["issues"], "files_created": files,
            "handling": "build_deck refused to build; the level's slides were restored and the deck was built in a new folder",
            "recheck": fixed["status"]}


def path_outside(sandbox, outline):
    outside = sandbox.workspace.parent / "escaped_deck_demo.pptx"
    found = []
    for name in ("../../../escaped_deck_demo.pptx", str(outside)):
        result, files = sandbox.build("path", outline, name)
        found += result["issues"]
    if outside.exists():
        raise AssertionError("a file was written outside the workspace")
    fixed, _ = sandbox.build("path", outline, "safe-name.pptx")
    return {"failure": "output path outside the folder", "input": "output_name with '..', then an absolute path",
            "found": found, "files_created": files,
            "handling": "both names were rejected before writing; a plain file name was used instead",
            "recheck": fixed["status"]}


def layout_violation(sandbox, outline):
    """The schema stops long text early, so damage a saved file to show that the file check works by itself."""
    built, _ = sandbox.build("layout", outline)
    deck = sandbox.workspace / built["path"].lstrip("/")
    prs = Presentation(str(deck))
    index = next(i for i, s in enumerate(outline["slides"]) if s["kind"] == "bullets")
    shapes = {shape.name: shape for shape in prs.slides[index].shapes}
    shapes["bullet 1"].left = prs.slide_width - shapes["bullet 1"].width // 2
    shapes["bullet 2"].text_frame.paragraphs[0].runs[0].text = "טקסט ארוך מדי " * 40
    broken = deck.with_name("broken.pptx")
    prs.save(str(broken))
    slides, _ = check_schema(outline["slides"])
    _, issues = check_deck(broken, slides)
    broken.unlink()
    fixed, files = sandbox.build("layout", outline, "rebuilt.pptx")
    return {"failure": "layout constraint", "input": "one text box moved past the edge, another filled with long text",
            "found": [issue.model_dump() for issue in issues], "files_created": files,
            "handling": "the damaged file was discarded and the deck was rebuilt from its outline under a new name",
            "recheck": fixed["status"]}


def run_demos(outline):
    results = []
    for demo in (missing_level, path_outside, layout_violation):
        with tempfile.TemporaryDirectory() as folder:
            workspace = Path(folder) / "workspace"
            workspace.mkdir()
            results.append(demo(Sandbox(workspace), outline))
    return results


def save_report(results, path=REPORT):
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps(results, ensure_ascii=False, indent=2), "utf-8")


if __name__ == "__main__":
    source = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "final" / "outline.json"
    demos = run_demos(json.loads(source.read_text("utf-8")))
    save_report(demos)
    print(json.dumps(demos, ensure_ascii=False, indent=2))
    sys.exit(not all(d["found"] and d["recheck"] == "ok" for d in demos))
