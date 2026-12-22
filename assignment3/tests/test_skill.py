"""The skill is valid and reachable through the backend. No API key: the model is scripted."""

import importlib.util
import json
import re
import unittest
from pathlib import Path

import yaml
from deepagents import create_deep_agent
from deepagents.backends import FilesystemBackend
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage, ToolMessage

WORKSPACE = Path(__file__).resolve().parents[1] / "workspace"
SKILL_DIR = WORKSPACE / "skills" / "four-levels-he-deck"
VIRTUAL = "/skills/four-levels-he-deck/SKILL.md"


class ScriptedModel(GenericFakeChatModel):
    """Replays fixed messages and records the prompts it was given."""

    prompts: list = []

    def bind_tools(self, tools, **kwargs):
        return self

    def _generate(self, messages, *args, **kwargs):
        self.prompts.append(messages)
        return super()._generate(messages, *args, **kwargs)


class SkillTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.text = (SKILL_DIR / "SKILL.md").read_text(encoding="utf-8")
        cls.meta = yaml.safe_load(cls.text.split("---")[1])

    def test_frontmatter(self):
        self.assertEqual(self.meta["name"], SKILL_DIR.name)
        self.assertTrue(0 < len(self.meta["description"]) <= 1024)

    def test_no_todo_left_as_an_instruction_gap(self):
        self.assertNotIn("TODO:", self.text)

    def test_referenced_files_exist(self):
        paths = re.findall(r"`(/skills/[^`]+)`", self.text)
        self.assertEqual(len(paths), 3)
        for path in paths:
            self.assertTrue((WORKSPACE / path.lstrip("/")).is_file(), path)

    def test_levels_cite_known_sources(self):
        known = {s["id"] for s in json.loads((WORKSPACE / "sources.json").read_text("utf-8"))}
        levels = (SKILL_DIR / "references/levels.md").read_text(encoding="utf-8")
        lines = re.findall(r"^מקורות: (.+)$", levels, re.M)
        self.assertEqual(len(lines), 5)
        for line in lines:
            self.assertLessEqual(set(re.findall(r"`(\w+)`", line)), known)

    def test_agent_sees_description_then_reads_full_skill(self):
        read = {"name": "read_file", "args": {"file_path": VIRTUAL, "limit": 1000}, "id": "c1"}
        model = ScriptedModel(messages=iter([AIMessage("", tool_calls=[read]), AIMessage("done")]))
        agent = create_deep_agent(
            model=model, skills=["/skills/"],
            backend=FilesystemBackend(root_dir=str(WORKSPACE), virtual_mode=True))
        result = agent.invoke({"messages": [("user", "Build the deck")]})

        system = str(model.prompts[0][0].content)
        self.assertIn(self.meta["description"][:60], system)
        self.assertNotIn("## תיקון כשל", system)
        reply = next(m for m in result["messages"] if isinstance(m, ToolMessage))
        self.assertIn("## מבנה המצגת", reply.content)
        self.assertIn("## תיקון כשל", reply.content)


class ScenarioTest(unittest.TestCase):
    """Outputs that levels.md calls 'measured' are really measured here."""

    @classmethod
    def setUpClass(cls):
        spec = importlib.util.spec_from_file_location(
            "course_catalog", SKILL_DIR / "assets/course_catalog.py")
        cls.catalog = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.catalog)
        cls.levels = (SKILL_DIR / "references/levels.md").read_text(encoding="utf-8")

    def test_tool_outputs(self):
        for code in ("AI101", "ZZ999"):
            self.assertIn(str(self.catalog.course_lookup.invoke({"code": code})), self.levels)

    def test_graph_outputs(self):
        graph = self.catalog.build_graph()
        for code in ("AI101", "ZZ999"):
            answer = graph.invoke({"course_code": code, "facts": {}, "answer": ""})["answer"]
            self.assertIn(answer, self.levels)


if __name__ == "__main__":
    unittest.main()
