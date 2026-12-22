"""Shared scenario for all four levels: a course assistant with a fictional catalog.

Adapted from the running example in lecture 5 (Dr. Paul Abrahami), slides 4, 9 and 14-20.
"""

from langchain_core.tools import tool
from langgraph.graph import END, START, StateGraph
from typing_extensions import TypedDict

COURSE_DATA = {
    "AI101": {"name": "AI Engineering", "prerequisite": "Python"},
    "DB201": {"name": "Databases", "prerequisite": "SQL"},
}


@tool
def course_lookup(code: str) -> dict:
    """Look up a course in the synthetic course catalog."""
    return COURSE_DATA.get(code.upper(), {"error": "Unknown course"})


class LookupState(TypedDict):
    course_code: str
    facts: dict[str, str]
    answer: str


def lookup(state: LookupState) -> dict:
    return {"facts": COURSE_DATA.get(state["course_code"], {})}


def format_answer(state: LookupState) -> dict:
    facts = state["facts"]
    return {"answer": f'{facts["name"]}: {facts["prerequisite"]}'}


def unknown(state: LookupState) -> dict:
    return {"answer": "Unknown course code"}


def route(state: LookupState) -> str:
    return "answer" if state["facts"] else "unknown"


def build_graph():
    builder = StateGraph(LookupState)
    builder.add_node("lookup", lookup)
    builder.add_node("answer", format_answer)
    builder.add_node("unknown", unknown)
    builder.add_edge(START, "lookup")
    builder.add_conditional_edges("lookup", route, {"answer": "answer", "unknown": "unknown"})
    builder.add_edge("answer", END)
    builder.add_edge("unknown", END)
    return builder.compile()
