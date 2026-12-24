"""Build real files from test outlines and inspect them. No model and no API key."""

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]

import deck_builder as builder
import deck_kit as kit
import outline_schema as schema
from deck_checks import check_deck
from deck_kit import LRM
from outline_fixture import fullest_outline, valid_outline
from pptx import Presentation
from pptx.oxml.ns import qn
from pptx.util import Inches, Pt


class BuilderTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.workspace = Path(folder.name).resolve()
        self.run_dir = self.workspace / "runs/r1"
        self.run_dir.mkdir(parents=True)
        # Example execution is covered in test_outline_schema.py.
        patcher = mock.patch.object(schema, "check_code", return_value=[])
        patcher.start()
        self.addCleanup(patcher.stop)

    def write(self, outline):
        (self.run_dir / "outline.json").write_text(json.dumps(outline, ensure_ascii=False), "utf-8")

    def build(self, name="deck.pptx", spec="/runs/r1/outline.json"):
        return builder.build_file(spec, name, self.workspace)

    def assert_path_error(self, result):
        self.assertEqual((result["status"], result["issues"][0]["check"]), ("failed", "path"), result)

    def test_builds_all_slides_into_one_file(self):
        self.write(valid_outline())
        result = self.build()
        self.assertEqual(result["issues"], [])
        self.assertEqual((result["status"], result["path"], result["slide_count"]), ("ok", "/runs/r1/deck.pptx", 22))
        self.assertEqual(len(Presentation(str(self.run_dir / "deck.pptx")).slides), 22)
        self.assertEqual(json.loads((self.run_dir / "deck.spec.json").read_text("utf-8")), valid_outline())

    def test_longest_allowed_content_fits(self):
        self.write(fullest_outline())
        self.assertEqual(self.build()["issues"], [])

    def test_second_build_does_not_overwrite(self):
        self.write(valid_outline())
        self.build()
        before = (self.run_dir / "deck.pptx").read_bytes()
        self.assert_path_error(self.build())
        self.assertEqual((self.run_dir / "deck.pptx").read_bytes(), before)

    def test_invalid_outline_creates_no_file(self):
        outline = valid_outline()
        outline["slides"].pop(4)
        self.write(outline)
        self.assertEqual(self.build()["status"], "failed")
        self.assertEqual([p.name for p in self.run_dir.iterdir()], ["outline.json"])

    def test_output_name_cannot_leave_the_folder(self):
        self.write(valid_outline())
        for name in ("../deck.pptx", "/tmp/deck.pptx", "a/b.pptx", "..\\deck.pptx", "deck.pdf", "", "..pptx"):
            with self.subTest(name=name):
                self.assert_path_error(self.build(name))
        self.assertEqual([p.name for p in self.run_dir.iterdir()], ["outline.json"])

    def test_output_symlink_is_rejected(self):
        self.write(valid_outline())
        (self.run_dir / "deck.pptx").symlink_to(self.workspace / "outside.pptx")
        self.assert_path_error(self.build())
        self.assertFalse((self.workspace / "outside.pptx").exists())

    def test_spec_path_must_stay_in_runs(self):
        (self.workspace / "secret.json").write_text("{}", "utf-8")
        (self.run_dir / "link.json").symlink_to(self.workspace / "secret.json")
        for spec in ("/secret.json", "/runs/../secret.json", "/runs/r1/link.json", "/etc/passwd",
                     "/runs/r1/missing.json"):
            with self.subTest(spec=spec):
                self.assert_path_error(self.build(spec=spec))

    def test_broken_json_is_reported(self):
        (self.run_dir / "outline.json").write_text("{", "utf-8")
        self.assert_path_error(self.build())


class DeckCheckTest(unittest.TestCase):
    """Damage a good file and make sure that the check notices."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "deck.pptx"
        self.slides, _ = schema.check_schema(valid_outline()["slides"])
        self.prs = builder.build_presentation(self.slides, schema.load_sources(), "בדיקה")

    def problems(self):
        self.prs.save(str(self.path))
        return [(i.check, i.slide_id, i.message) for i in check_deck(self.path, self.slides)[1]]

    def shape(self, index, name):
        return next(s for s in self.prs.slides[index].shapes if s.name == name)

    def assert_found(self, check, slide_id, fragment):
        found = self.problems()
        self.assertTrue(any(c == check and i == slide_id and fragment in m for c, i, m in found), found)

    def test_good_file(self):
        self.assertEqual(self.problems(), [])

    def test_titles_are_real_placeholders(self):
        self.assertEqual([p.shapes.title.text_frame.text.replace(LRM, "") for p in self.prs.slides],
                         [s.title for s in self.slides])
        self.assertEqual({p.slide_layout.name for p in self.prs.slides}, {"Cover", "Content"})
        self.assertEqual(self.prs.core_properties.title, "בדיקה")

    def test_flow_arrows_are_glued_to_their_nodes(self):
        names = {s.shape_id: s.name for s in self.prs.slides[3].shapes}
        ends = []
        for line in self.prs.slides[3].shapes._spTree.iter(qn("p:cNvCxnSpPr")):
            ends.append(tuple(names[int(line.find(qn(tag)).get("id"))] for tag in ("a:stCxn", "a:endCxn")))
        self.assertEqual(ends, [("node code", "node model"), ("node code", "node tool")])

    def test_only_the_current_level_is_colored(self):
        strip = [s.fill.fore_color.rgb for s in self.prs.slides[6].shapes
                 if s.top == Inches(kit.BAR_H) and s.height == Inches(0.12)]
        self.assertEqual(strip, [kit.MUTED, kit.LEVEL_COLORS[1], kit.MUTED, kit.MUTED])

    def test_missing_and_corrupt_file(self):
        self.assertIn("not created", check_deck(self.path, self.slides)[1][0].message)
        self.path.write_bytes(b"not a pptx")
        self.assertIn("does not open", check_deck(self.path, self.slides)[1][0].message)

    def test_wrong_slide_count(self):
        ids = self.prs.slides._sldIdLst
        ids.remove(ids[-1])
        self.assert_found("file", None, "21 slides")

    def test_changed_title_and_notes(self):
        self.shape(1, "title").text_frame.paragraphs[0].runs[0].text = "אחר"
        self.prs.slides[2].notes_slide.notes_text_frame.text = ""
        self.assert_found("file", "goals", "title")
        self.assert_found("file", "architecture", "notes")

    def test_shape_outside_the_slide(self):
        self.shape(1, "bullet 1").left = self.prs.slide_width
        self.assert_found("layout", "goals", "beyond")

    def test_wrong_direction_font_and_size(self):
        self.shape(1, "bullet 1").text_frame.paragraphs[0]._p.pPr.set("rtl", "0")
        run = self.shape(4, "code").text_frame.paragraphs[0].runs[0]
        run.font.name, run.font.size = "Arial", Pt(8)
        self.assert_found("layout", "goals", "right to left")
        self.assert_found("layout", "building-blocks-code", "font Arial")
        self.assert_found("layout", "building-blocks-code", "smaller than 14")

    def test_overflowing_text(self):
        self.shape(1, "bullet 1").text_frame.paragraphs[0].runs[0].text = "מילה " * 80
        self.assert_found("layout", "goals", "shorten or split")


if __name__ == "__main__":
    unittest.main()
