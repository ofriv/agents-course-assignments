"""A minimal valid outline for tests only. It is repetitive on purpose and is not the submitted deck."""

import copy

NOTES = ("הערה לבדיקה בלבד שמסבירה את הקשר בין השקופית הזאת לבין השלב הקודם במצגת, "
         "את המגבלה העיקרית של המנגנון המוצג, ואת מה שנשאר באחריות המפתח בכל מקרה.")
TOOL_CODE = 'print(course_lookup.invoke({"code": "AI101"}))'
GRAPH_CODE = """builder = StateGraph(LookupState)
builder.add_node("lookup", lookup)
builder.add_node("answer", format_answer)
builder.add_edge(START, "lookup")
builder.add_edge("lookup", "answer")
builder.add_edge("answer", END)
graph = builder.compile()
print(graph.invoke({"course_code": "AI101"})["answer"])"""
AGENT_CODE = "agent = create_agent(model=llm, tools=[course_lookup])"
DEEP_CODE = "agent = create_deep_agent(model=llm, tools=[course_lookup])"


def slide(id, topic, kind, **fields):
    return {"id": id, "title": f"כותרת {id}", "topic": topic, "kind": kind,
            "notes": NOTES, "source_ids": ["lab1"], **fields}


FLOW = {"rows": [[{"id": "code", "label": "הקוד שלנו", "role": "code"}],
                 [{"id": "model", "label": "המודל", "role": "model"},
                  {"id": "tool", "label": "course_lookup", "role": "tool"}]],
        "edges": [{"source": "code", "target": "model", "label": "tool_calls", "two_way": True},
                  {"source": "code", "target": "tool"}]}


def bullets(id, topic, first="שורה ראשונה"):
    return slide(id, topic, "bullets", bullets=[first, "שורה שנייה"])


def level(topic, api, code, output, output_kind):
    return [
        {**bullets(f"{topic.replace('_', '-')}-api", topic, f"המנגנון של {api}"), "flow": copy.deepcopy(FLOW)},
        slide(f"{topic.replace('_', '-')}-code", topic, "code", code=code, highlight=[1],
              depends_on=["course_catalog"],
              input="AI101", expected_output=output, output_kind=output_kind),
        slide(f"{topic.replace('_', '-')}-result", topic, "result", outcome="תוצאה", limitation="מגבלה",
              use_case="שימוש", developer_responsibility="אחריות"),
    ]


def valid_outline():
    return {"title": "מצגת בדיקה", "slides": [
        {**slide("cover", "opening", "title", subtitle="כותרת משנה"), "notes": "", "source_ids": []},
        bullets("goals", "opening"),
        slide("architecture", "opening", "diagram",
              steps=[{"label": f"שלב {n}", "detail": "פירוט"} for n in (1, 2, 3)]),
        *level("building_blocks", "ChatOpenAI ושל @tool", TOOL_CODE,
               "{'name': 'AI Engineering', 'prerequisite': 'Python'}", "measured"),
        *level("orchestration", "StateGraph", GRAPH_CODE, "AI Engineering: Python", "measured"),
        *level("agent", "create_agent", AGENT_CODE, "Python", "illustrative"),
        *level("harness", "create_deep_agent", DEEP_CODE, "Python", "illustrative"),
        slide("compare", "comparison", "table", rows=[["רמה", "API"], ["תזמור", "StateGraph"], ["סוכן", "create_agent"]]),
        bullets("choose", "comparison"),
        bullets("process-skill", "process"), bullets("process-flow", "process"), bullets("process-checks", "process"),
        bullets("summary", "closing"),
        slide("sources", "closing", "sources", note="כל המקורות שבהם נעשה שימוש"),
    ]}


def _fill(limit, words="הפונקציה create_agent() מחזירה גרף מוכן (כולל לולאת כלים), ולכן אין צורך ב-compile. "):
    return (words * 9)[:limit].strip().ljust(limit, "א")


def fullest_flow():
    import outline_schema as s

    def row(r, size):
        return [{"id": f"n{r}-{c}", "label": "W" + "x" * (s.NODE_LABEL[size] - 1), "role": role}
                for c, role in zip(range(size), ("model", "code", "tool") if size > 1 else ("io",))]

    return {"rows": [row(0, 1), row(1, 2), row(2, 1), row(3, 3)],
            "edges": [{"source": "n0-0", "target": "n1-0", "label": "e" * s.MAX_EDGE, "two_way": True},
                      {"source": "n0-0", "target": "n1-1", "label": "e" * s.MAX_EDGE},
                      {"source": "n1-0", "target": "n1-1", "label": "e" * s.MAX_EDGE},
                      {"source": "n1-0", "target": "n2-0"}, {"source": "n1-1", "target": "n2-0"},
                      *({"source": "n2-0", "target": f"n3-{c}"} for c in range(3))]}


def fullest_outline():
    """Every field at its maximum length, to test the templates under the worst allowed case."""
    import outline_schema as s

    outline = valid_outline()
    ids = [source["id"] for source in s.load_sources()]
    outline["slides"].insert(-2, bullets("extra-1", "closing"))
    outline["slides"].insert(-2, bullets("extra-2", "closing"))
    for page in outline["slides"]:
        page["title"] = _fill(s.MAX_TITLE)
        if page["kind"] != "title":
            page["source_ids"] = ids
        if page["kind"] == "title":
            page["subtitle"] = _fill(s.MAX_SUBTITLE)
        elif page.get("flow"):
            api = page["bullets"][0]  # Coverage needs the API name.
            page["bullets"] = [api] + [_fill(s.MAX_FLOW_BULLET)] * (s.MAX_FLOW_BULLETS - 1)
            page["flow"] = fullest_flow()
        elif page["kind"] == "bullets":
            page["bullets"] = [_fill(s.MAX_BULLET)] * 5
        elif page["kind"] == "code":
            line = 'value = "AI101"  # ' + page["code"].split("\n")[-1][:20].replace("\n", " ")
            page["code"] = "\n".join([line.ljust(s.MAX_CODE_WIDTH, "x")] * s.MAX_CODE_LINES)
            page["highlight"] = [1, 7, s.MAX_CODE_LINES]
            page["expected_output"] = "\n".join(["x" * s.MAX_OUTPUT_WIDTH] * s.MAX_OUTPUT_LINES)
            page["input"] = "course_lookup ".ljust(s.MAX_OUTPUT_WIDTH, "x")
        elif page["kind"] == "result":
            for field in ("outcome", "limitation", "use_case", "developer_responsibility"):
                page[field] = _fill(s.MAX_RESULT)
        elif page["kind"] == "table":
            page["rows"] = [[_fill(s.MAX_CELL)] * 4] * 6
        elif page["kind"] == "diagram":
            page["steps"] = [{"label": _fill(s.MAX_LABEL), "detail": _fill(s.MAX_DETAIL)}] * 6
        elif page["kind"] == "sources":
            page["note"] = _fill(s.MAX_SOURCES_NOTE)
    return outline
