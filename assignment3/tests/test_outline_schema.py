"""Brief, outline contract and local examples. No model and no API key."""

import functools
import json
import re
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]

import outline_schema as schema
from outline_fixture import valid_outline

CONTRACT = (schema.WORKSPACE / "skills/four-levels-he-deck/references/outline-contract.md").read_text("utf-8")


# Every distinct example really runs; an identical one is not run again in each test.
_seen = functools.cache(lambda before, code: schema_run_example(list(before), code))
schema_run_example = schema.run_example


class OutlineTest(unittest.TestCase):
    def setUp(self):
        patcher = mock.patch.object(schema, "run_example", lambda before, code: _seen(tuple(before), code))
        patcher.start()
        self.addCleanup(patcher.stop)
        self.brief, self.sources = schema.load_brief(), schema.load_sources()
        self.outline = valid_outline()
        self.by_id = {s["id"]: s for s in self.outline["slides"]}

    def issues(self):
        return [(i.check, i.slide_id, i.message)
                for i in schema.validate_outline(self.outline, self.brief, self.sources)]

    def assert_only(self, check, slide_id, fragment):
        found = self.issues()
        self.assertEqual(len(found), 1, found)
        self.assertEqual(found[0][:2], (check, slide_id))
        self.assertIn(fragment, found[0][2])

    def test_valid_outline_has_no_issues_and_runs_local_examples(self):
        self.assertEqual(len(self.outline["slides"]), 22)
        self.assertEqual(self.issues(), [])

    def test_brief_sources_exist(self):
        self.assertLessEqual(set(self.brief.allowed_sources), {s["id"] for s in self.sources})

    def test_long_line_is_reported_once_on_its_slide(self):
        self.by_id["goals"]["bullets"][0] = "א" * 96
        self.assert_only("schema", "goals", "at most 95")

    def test_unknown_field(self):
        self.by_id["goals"]["color"] = "red"
        self.assert_only("schema", "goals", "color")

    def test_level_without_a_flow(self):
        del self.by_id["agent-api"]["flow"]
        self.assert_only("coverage", None, "level 'agent' has no 'flow'")

    def test_flow_that_cannot_be_drawn(self):
        def edge(source, target, **more):
            return {"source": source, "target": target, **more}

        flow = self.by_id["agent-api"]["flow"]
        good = flow["edges"]
        for edges, fragment in (
            ([*good, edge("model", "nowhere")], "no node 'nowhere'"),
            ([*good, edge("model", "code")], "already connected"),
            ([good[0], edge("tool", "code")], "one row down"),
            ([good[0]], "nodes without an edge: tool"),
        ):
            with self.subTest(fragment=fragment):
                flow["edges"] = edges
                self.assert_only("schema", "agent-api", fragment)
        flow["edges"] = good
        flow["rows"][1][1]["label"] = "x" * 16
        self.assert_only("schema", "agent-api", "longer than 15")

    def test_long_bullet_next_to_a_flow(self):
        self.by_id["agent-api"]["bullets"][1] = "א" * 76
        self.assert_only("schema", "agent-api", "at most 75")

    def test_highlight_must_point_at_code(self):
        self.by_id["agent-code"]["highlight"] = [2]
        self.assert_only("schema", "agent-code", "highlight 2")

    def test_missing_level(self):
        self.outline["slides"] = [s for s in self.outline["slides"] if s["topic"] != "agent"]
        self.assertTrue(any("level 'agent' has 0 content slides" in m for _, _, m in self.issues()))

    def test_levels_out_of_order(self):
        slides = self.outline["slides"]
        slides[3:6], slides[6:9] = slides[6:9], slides[3:6]
        self.assertTrue(any("in order" in m for _, _, m in self.issues()))

    def test_duplicate_id(self):
        self.by_id["choose"]["id"] = "goals"
        self.assert_only("coverage", "goals", "more than one")

    def test_unknown_source(self):
        self.by_id["goals"]["source_ids"] = ["wikipedia"]
        self.assert_only("integrity", "goals", "wikipedia")

    def test_short_notes(self):
        self.by_id["goals"]["notes"] = "קצר מדי"
        self.assert_only("integrity", "goals", "2 words")

    def test_todo_as_a_word_is_not_a_placeholder(self):
        self.by_id["goals"]["bullets"][1] = "תכנון משימות (todo) בתוך הסוכן"
        self.assertEqual(self.issues(), [])

    def test_mixed_language_input(self):
        self.by_id["agent-code"]["input"] = "What does AI101 require? ואז: And DB201?"
        self.assert_only("integrity", "agent-code", "mixes Hebrew")

    def test_placeholder_and_markdown(self):
        self.by_id["goals"]["bullets"][1] = "TODO"
        self.assert_only("integrity", "goals", "TODO")
        self.by_id["goals"]["bullets"][1] = "הפונקציה `x`"
        self.assert_only("integrity", "goals", "Markdown")

    def test_syntax_error(self):
        self.by_id["agent-code"]["code"] = "agent = create_agent(tools=[course_lookup]"
        self.assert_only("code", "agent-code", "invalid Python")

    def test_wrong_measured_output(self):
        self.by_id["orchestration-code"]["expected_output"] = "Databases: SQL"
        self.assert_only("code", "orchestration-code", "AI Engineering: Python")

    def test_undeclared_dependency_is_caught_by_running(self):
        self.by_id["building-blocks-code"]["depends_on"] = []
        self.assert_only("code", "building-blocks-code", "NameError")

    def test_measured_code_cannot_touch_files_or_other_modules(self):
        for line, name in (("import os  # AI101", "os"), ('open("AI101")', "open"),
                           ("AI101.__class__", "__class__")):
            self.by_id["building-blocks-code"]["code"] = line
            self.assert_only("code", "building-blocks-code", name)

    def test_contract_example_is_valid(self):
        example = json.loads(re.findall(r"```json\n(.+?)```", CONTRACT, re.S)[1])
        flow = json.loads(re.findall(r"```json\n(.+?)```", CONTRACT, re.S)[0])
        schema.Flow.model_validate(flow)
        slides, issues = schema.check_schema([example])
        self.assertEqual(issues + schema.check_integrity(slides, self.brief, self.sources)
                         + schema.check_code(slides), [])

    def test_contract_states_the_enforced_limits(self):
        s = schema
        for phrase in (f"עד {s.MAX_TITLE} תווים", f"עד {s.MAX_SUBTITLE} תווים", f"עד {s.MAX_BULLET} תווים",
                       f"עד {s.MAX_CODE_LINES} שורות, עד {s.MAX_CODE_WIDTH} תווים",
                       f"עד {s.MAX_OUTPUT_LINES} שורות, עד {s.MAX_OUTPUT_WIDTH} תווים",
                       f"עד {s.MAX_RESULT} תווים", f"עד {s.MAX_CELL} תווים בתא", f"עד {s.MAX_LABEL} תווים",
                       f"עד {s.MAX_SOURCES_NOTE} תווים",
                       f"עד {s.MAX_FLOW_BULLETS} שורות, עד {s.MAX_FLOW_BULLET} תווים", f"2-{s.MAX_FLOW_ROWS} שורות",
                       f"עד {s.NODE_LABEL[1]} תווים לצומת יחיד בשורה, עד {s.NODE_LABEL[2]} בשורה של שניים, "
                       f"עד {s.NODE_LABEL[3]} בשורה של שלושה", f"`label` עד {s.MAX_EDGE} תווים",
                       f"1-{s.MAX_HIGHLIGHT} מספרי שורות", f"{s.MIN_NOTES}-{s.MAX_NOTES} מילים",
                       *(f"`{module}`" for module in s.SAFE_IMPORTS)):
            self.assertIn(phrase, CONTRACT)


if __name__ == "__main__":
    unittest.main()
