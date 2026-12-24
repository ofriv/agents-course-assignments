"""The full agent loop with a scripted model: real tools, real files, no API key."""

import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]

import deck_agent
import outline_schema as schema
from langchain_core.messages import AIMessage
from outline_fixture import valid_outline
from test_skill import ScriptedModel

RUN = "/runs/t1"


def call(name, **args):
    call.count += 1
    return AIMessage("", tool_calls=[{"name": name, "args": args, "id": f"c{call.count}"}])


call.count = 0


def read_skill():
    return call("read_file", file_path=deck_agent.SKILL_PATH, limit=1000)


def write(outline, number, path=None):
    return call("write_file", file_path=path or f"{RUN}/round_{number}/outline.json",
                content=json.dumps(outline, ensure_ascii=False))


def build(number):
    return call("build_deck", spec_path=f"{RUN}/round_{number}/outline.json", output_name=f"four_levels_r{number}.pptx")


def without_level():
    outline = valid_outline()
    outline["slides"] = [s for s in outline["slides"] if s["topic"] != "harness"]
    return outline


class RecordingModel(ScriptedModel):
    requests: list = []

    def _generate(self, messages, *args, **kwargs):
        self.requests.append([(m.type, str(m.content), str(getattr(m, "tool_calls", ""))) for m in messages])
        return super()._generate(messages, *args, **kwargs)


class AgentLoopTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.workspace = Path(folder.name).resolve()
        for name in ("skills", "brief.json", "sources.json"):
            source = ROOT / "workspace" / name
            (shutil.copytree if source.is_dir() else shutil.copy)(source, self.workspace / name)
        patcher = mock.patch.object(schema, "check_code", return_value=[])
        patcher.start()
        self.addCleanup(patcher.stop)

    def run_agent(self, *messages, **limits):
        model = ScriptedModel(messages=iter(messages))
        report = deck_agent.run(model, self.workspace, {**deck_agent.LIMITS, **limits}, "t1")
        self.assertEqual(json.loads((self.workspace / "runs/t1/report.json").read_text("utf-8")), report)
        return report

    def trace(self):
        return [json.loads(line) for line in (self.workspace / "runs/t1/trace.jsonl").read_text("utf-8").splitlines()]

    def test_success_in_first_round(self):
        report = self.run_agent(read_skill(), write(valid_outline(), 0), build(0), AIMessage("done"))
        self.assertEqual((report["status"], len(report["rounds"]), report["model_calls"]), ("passed", 1, 4), report)
        self.assertEqual(report["deck"], f"{RUN}/round_0/four_levels_r0.pptx")
        self.assertEqual([e["tool"] for e in self.trace() if e["event"] == "tool_call"],
                         ["read_file", "write_file", "build_deck"])

    def test_missing_level_is_reported_then_repaired(self):
        report = self.run_agent(read_skill(), write(without_level(), 0), build(0), AIMessage("built!"),
                                call("edit_file", file_path=f"{RUN}/round_1/outline.json",
                                     old_string='"topic": "comparison"', new_string='"topic": "harness"', replace_all=True),
                                AIMessage("fixed!"))
        # The model claimed success twice; the files say otherwise.
        self.assertEqual([r["result"] for r in report["rounds"][:2]], ["failed", "failed"])
        self.assertIn("coverage", {i["check"] for i in report["rounds"][0]["issues"]})
        self.assertEqual(report["rounds"][1]["slides_changed"]["edited"], ["compare", "choose"])

    def test_repair_succeeds_and_keeps_both_rounds(self):
        broken = valid_outline()
        broken["slides"][1]["title"] = "א" * 200
        report = self.run_agent(read_skill(), write(broken, 0), build(0), AIMessage("done"),
                                call("edit_file", file_path=f"{RUN}/round_1/outline.json",
                                     old_string="א" * 200, new_string="מטרות"),
                                build(1), AIMessage("done"))
        self.assertEqual((report["status"], [r["result"] for r in report["rounds"]]), ("passed", ["failed", "ok"]), report)
        self.assertEqual(report["rounds"][1]["slides_changed"], {"added": [], "removed": [], "edited": ["goals"]})
        self.assertIn("א" * 200, (self.workspace / "runs/t1/round_0/outline.json").read_text("utf-8"))

    def test_history_is_only_appended_to_across_rounds(self):
        """Claude rejects a repair round if any earlier message differs, even in the order of tool results."""
        def read(*paths):
            return AIMessage("", tool_calls=[call("read_file", file_path=p, limit=1000).tool_calls[0] for p in paths])

        folder = "/skills/four-levels-he-deck"
        def many():
            return [read("/brief.json", deck_agent.SKILL_PATH),
                    read("/sources.json", f"{folder}/references/levels.md", f"{folder}/assets/course_catalog.py",
                         f"{folder}/references/outline-contract.md")]

        model = RecordingModel(messages=iter([
            *many(), write(without_level(), 0), AIMessage("done"),
            *many(), AIMessage("done"), *many(), AIMessage("done")]), profile=deck_agent.PROFILE)
        report = deck_agent.run(model, self.workspace, run_id="t1")
        self.assertEqual((len(report["rounds"]), report["error"]), (3, None))
        self.assertGreater(len(model.requests[-1]), 30)
        for before, after in zip(model.requests, model.requests[1:]):
            self.assertEqual(after[:len(before)], before)

    def test_stops_after_two_repairs_with_open_issues(self):
        report = self.run_agent(read_skill(), write(without_level(), 0), AIMessage("done"),
                                AIMessage("done"), AIMessage("done"), AIMessage("never used"))
        self.assertEqual((report["status"], report["stopped_by"], len(report["rounds"])), ("failed", "repair limit", 3))
        self.assertTrue(report["remaining_issues"])
        self.assertIsNone(report["deck"])

    def test_model_call_limit(self):
        report = self.run_agent(*[read_skill() for _ in range(9)], model_calls_per_round=3, model_calls_total=5)
        self.assertEqual((report["status"], report["stopped_by"], report["model_calls"]), ("failed", "model call limit", 5))

    def test_time_limit(self):
        report = self.run_agent(read_skill(), seconds_total=-1)
        self.assertEqual((report["status"], report["stopped_by"], report["model_calls"]), ("failed", "time limit", 0))

    def test_model_error_is_reported(self):
        report = self.run_agent()  # The script is empty, so the first call raises.
        self.assertEqual((report["status"], len(report["rounds"])), ("error", 1))
        self.assertTrue(report["error"])

    def test_agent_can_write_only_its_outline(self):
        targets = ["/brief.json", deck_agent.SKILL_PATH, "/runs/other/outline.json", f"{RUN}/round_0/deck.pptx",
                   "/runs/t1/round_0/../../../brief.json"]
        before = (self.workspace / "brief.json").read_bytes()
        self.run_agent(*[write({}, 0, path) for path in targets], AIMessage("done"), repair_rounds=0)
        self.assertEqual([e["ok"] for e in self.trace() if e["event"] == "tool_call"], [False] * len(targets))
        self.assertEqual((self.workspace / "brief.json").read_bytes(), before)

    def test_skipping_the_skill_is_not_a_pass(self):
        report = self.run_agent(write(valid_outline(), 0), build(0), AIMessage("done"))
        self.assertEqual((report["status"], report["evidence"]["skill_read"]), ("failed", False))

    def test_trace_has_no_file_contents(self):
        self.run_agent(read_skill(), write(valid_outline(), 0), build(0), AIMessage("done"))
        self.assertNotIn("הערה לבדיקה בלבד", json.dumps(self.trace(), ensure_ascii=False))


if __name__ == "__main__":
    unittest.main()
