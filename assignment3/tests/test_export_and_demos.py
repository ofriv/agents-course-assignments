"""Publishing rules and the three deliberate failures. No model; LibreOffice is replaced by a stub."""

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]

import export_deck
import failure_demos
import outline_schema as schema
from outline_fixture import valid_outline


def fake_pdf(deck, folder):
    (Path(folder) / f"{Path(deck).stem}.pdf").write_bytes(b"pdf")


class PublishTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.workspace, self.final = Path(folder.name) / "workspace", Path(folder.name) / "final"
        self.run_dir = self.workspace / "runs/r1"
        (self.run_dir / "round_0").mkdir(parents=True)
        for name in ("round_0/d.pptx", "round_0/d.spec.json", "trace.jsonl"):
            (self.run_dir / name).write_text(name)

    def publish(self, status):
        report = {"status": status, "deck": "/runs/r1/round_0/d.pptx"}
        (self.run_dir / "report.json").write_text(json.dumps(report))
        with mock.patch.object(export_deck, "to_pdf", side_effect=fake_pdf):
            return export_deck.publish("r1", self.workspace, self.final)

    def test_passed_run_is_published_with_its_own_spec(self):
        self.assertEqual(self.publish("passed"), ["four_levels.pdf", "four_levels.pptx", "outline.json",
                                                  "report.json", "trace.jsonl"])
        self.assertEqual((self.final / "outline.json").read_text(), "round_0/d.spec.json")

    def test_failed_run_is_refused(self):
        with self.assertRaises(ValueError):
            self.publish("failed")
        self.assertFalse(self.final.exists())


class FailureDemoTest(unittest.TestCase):
    def test_each_failure_is_found_and_recovers(self):
        with mock.patch.object(schema, "check_code", return_value=[]):
            missing, path, layout = failure_demos.run_demos(valid_outline())
        self.assertEqual({i["check"] for i in missing["found"]}, {"coverage"})
        self.assertEqual([i["check"] for i in path["found"]], ["path", "path"])
        self.assertEqual({i["check"] for i in layout["found"]}, {"layout"})
        self.assertEqual((missing["files_created"], path["files_created"]), ([], []))
        self.assertEqual([d["recheck"] for d in (missing, path, layout)], ["ok"] * 3)


if __name__ == "__main__":
    unittest.main()
