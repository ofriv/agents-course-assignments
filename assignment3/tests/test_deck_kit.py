"""Small local builder check: no model and no API key. Run: python -m unittest -v"""

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import deck_kit as kit
from pptx import Presentation

CODE = '''@tool
def course_lookup(code: str) -> dict:
    """Look up a course in the synthetic course catalog."""
    return COURSE_DATA.get(code.upper(), {"error": "Unknown course"})

print(course_lookup.invoke({"code": "AI101"}))'''


def build_sample(path):
    prs = kit.new_presentation()

    def page(title):
        slide = kit.add_page(prs)
        kit.add_title(slide, title)
        return slide

    kit.add_text(page("אבני בניין: ChatOpenAI והדקורטור @tool"), 0.6, 1.6, 12.1, 4, [
        "המודל מחזיר AIMessage (הודעה), ולא מפעיל את הכלי בעצמו.",
        "הקריאה llm.invoke() מחזירה content או tool_calls.",
        "הקוד שלנו מריץ את הפעולה, ומחזיר ToolMessage (עם tool_call_id).",
        "בקטלוג יש 4 רמות ו-12 שיעורים.",
    ], 22, name="body")
    kit.add_code(page("דוגמת קוד: course_lookup"), 0.6, 1.6, 12.1, 3, CODE)
    kit.add_table(page("השוואה בין הרמות"), 0.6, 1.6, 12.1, 3, [
        ["רמה", "API", "באחריות המפתח"],
        ["אבני בניין", "ChatOpenAI, @tool", "הלולאה כולה"],
        ["תזמור", "StateGraph", "צמתים, קשתות ו-State"],
        ["סוכן", "create_agent()", "כלים, הנחיות ובדיקות"],
    ])
    prs.save(path)


class DeckKitTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "sample.pptx"
            build_sample(path)
            cls.slides = list(Presentation(path).slides)

    def shape(self, index, name):
        return next(s for s in self.slides[index].shapes if s.name == name)

    def test_one_file_holds_all_slides(self):
        self.assertEqual(len(self.slides), 3)

    def test_hebrew_is_rtl_and_right_aligned(self):
        for p in self.shape(0, "body").text_frame.paragraphs:
            self.assertEqual((p._p.pPr.get("rtl"), p._p.pPr.get("algn")), ("1", "r"))

    def test_code_is_ltr_monospace_with_indentation(self):
        frame = self.shape(1, "code").text_frame
        self.assertEqual([p.text for p in frame.paragraphs], CODE.splitlines())
        for p in frame.paragraphs:
            self.assertEqual((p._p.pPr.get("rtl"), p._p.pPr.get("algn")), ("0", "l"))
            self.assertTrue(all(r.font.name == kit.CODE_FONT for r in p.runs))

    def test_code_is_colored_by_token(self):
        runs = [r for p in self.shape(1, "code").text_frame.paragraphs for r in p.runs]
        color = {r.text: r.font.color.rgb for r in runs}
        self.assertEqual(color["return"], kit.CODE_COLORS["keyword"])
        self.assertEqual(color['"AI101"'], kit.CODE_COLORS["string"])

    def test_first_table_column_is_rightmost(self):
        header = [cell.text for cell in self.shape(2, "table").table.rows[0].cells]
        self.assertEqual(header, ["באחריות המפתח", "API", "רמה"])

    def test_bidi_pins_only_token_punctuation(self):
        m = kit.LRM
        self.assertEqual(kit.bidi("עם invoke()"), f"עם invoke(){m}")
        self.assertEqual(kit.bidi("עם @tool"), f"עם {m}@tool")
        self.assertEqual(kit.bidi("מודל (LLM)."), "מודל (LLM).")
        self.assertEqual(kit.bidi("זה State."), "זה State.")


if __name__ == "__main__":
    unittest.main()
