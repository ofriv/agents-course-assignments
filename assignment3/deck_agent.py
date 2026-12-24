"""Run the Deep Agent that turns brief.json into a checked deck.

The host code, not the model, owns the loop: one initial build, at most two repair
rounds, and a limit on model calls and time. Every round has its own folder.

    python deck_agent.py        # needs ANTHROPIC_API_KEY and ANTHROPIC_MODEL in .env
"""

import json
import os
import shutil
import sys
import time
from datetime import datetime
from pathlib import Path

from deepagents import (FilesystemPermission, GeneralPurposeSubagentProfile, HarnessProfile,
                        create_deep_agent, register_harness_profile)
from deepagents.backends import FilesystemBackend
from dotenv import load_dotenv
from langchain.agents.middleware import (AgentMiddleware, ModelCallLimitMiddleware, ToolCallLimitMiddleware,
                                         hook_config)
from langchain_anthropic import ChatAnthropic
from langchain_core.messages import ToolMessage
from langgraph.checkpoint.memory import InMemorySaver

from deck_builder import make_tools, validate_file
from deck_checks import check_deck
from outline_schema import WORKSPACE, Issue, check_schema

SKILL_PATH = "/skills/four-levels-he-deck/SKILL.md"
LIMITS = {
    "repair_rounds": 2,             # After the initial build.
    "model_calls_per_round": 30,
    "model_calls_total": 60,
    "validate_outline_per_round": 3,
    "build_deck_per_round": 1,
    "seconds_total": 1800,          # Checked before each model call.
}
# Without a known context size, deepagents shortens old tool arguments after 20 messages. See StableHistory.
PROFILE = {"max_input_tokens": 1_000_000}
SYSTEM_PROMPT = """\
אתם יוצרים מצגות לימוד מתוך brief. עבדו לפי ה-Skill המתאים למשימה, וקראו אותו במלואו לפני שמתחילים.
מותר לכתוב רק לקובץ ה-outline שנמסר במשימה. אין לכם shell, ואין להסתמך על תוצרים של ריצות קודמות.
אין משתמש שיענה על שאלות באמצע: החליטו לבד בגבולות ה-brief, וסיימו בדיווח קצר."""
FIRST_TASK = """\
צרו את המצגת המתוארת ב-/brief.json.
spec_path: {spec}
output_name: {output}"""
REPAIR_TASK = """\
סבב תיקון {round} מתוך {total}. הבדיקה של הסבב הקודם נכשלה, ואלה הליקויים:
{issues}
{start}
תקנו לפי "תיקון כשל" ב-Skill, בדקו ובנו מחדש.
spec_path: {spec}
output_name: {output}"""


def make_model():
    load_dotenv(Path(__file__).with_name(".env"), override=True)
    name = os.getenv("ANTHROPIC_MODEL")
    if not name or not os.getenv("ANTHROPIC_API_KEY"):
        raise RuntimeError("Set ANTHROPIC_API_KEY and ANTHROPIC_MODEL in .env (see .env.example)")
    # One agent does all the work, so remove the default general-purpose subagent.
    register_harness_profile(f"anthropic:{name}", HarnessProfile(
        general_purpose_subagent=GeneralPurposeSubagentProfile(enabled=False)))
    # Streaming avoids HTTP timeouts, because the outline is one long tool call.
    return ChatAnthropic(model=name, max_tokens=64000, effort="medium", streaming=True, max_retries=2, timeout=600,
                         profile=PROFILE)


class StableHistory(AgentMiddleware):
    """Send tool results in the order of their calls.

    Results of parallel calls can change order when a repair round reloads the conversation. The API ties
    thinking blocks to the exact messages before them, and rejects a request whose history has changed.
    """

    def wrap_model_call(self, request, handler):
        order = {}
        for message in request.messages:
            for call in getattr(message, "tool_calls", None) or ():
                order[call["id"]] = len(order)
        messages, results = [], []
        for message in [*request.messages, None]:
            if isinstance(message, ToolMessage):
                results.append(message)
                continue
            messages += sorted(results, key=lambda m: order.get(m.tool_call_id, len(order)))
            results = []
            if message is not None:
                messages.append(message)
        return handler(request.override(messages=messages))


class RunLog(AgentMiddleware):
    """Writes trace.jsonl and enforces the time limit.

    File contents and model text are not logged, only paths, sizes, usage and the results of our own tools.
    """

    def __init__(self, path, seconds):
        super().__init__()
        self.path, self.seconds, self.started = path, seconds, time.monotonic()
        self.round, self.events, self.timed_out = 0, [], False

    def write(self, event, **fields):
        entry = {"t": round(time.monotonic() - self.started, 1), "round": self.round, "event": event, **fields}
        self.events.append(entry)
        with self.path.open("a", encoding="utf-8") as file:
            file.write(json.dumps(entry, ensure_ascii=False) + "\n")

    @hook_config(can_jump_to=["end"])
    def before_model(self, state, runtime):
        if time.monotonic() - self.started > self.seconds:
            self.timed_out = True
            self.write("time_limit")
            return {"jump_to": "end"}

    def wrap_model_call(self, request, handler):
        response = handler(request)
        message = response.result[-1]
        usage = getattr(message, "usage_metadata", None) or {}
        self.write("model_call", stop_reason=message.response_metadata.get("stop_reason"),
                   input_tokens=usage.get("input_tokens", 0), output_tokens=usage.get("output_tokens", 0),
                   cache_read=(usage.get("input_token_details") or {}).get("cache_read", 0))
        return response

    def wrap_tool_call(self, request, handler):
        name, args = request.tool_call["name"], request.tool_call["args"]
        shown = {key: args[key] for key in ("file_path", "path", "pattern", "limit", "spec_path", "output_name")
                 if key in args}
        if "content" in args:
            shown["content_chars"] = len(args["content"])
        result = handler(request)
        text = str(getattr(result, "content", ""))
        # Some tools report a refusal as text, so 'ok' looks at both.
        failed = getattr(result, "status", "success") == "error" or text.startswith("Error")
        fields = {"tool": name, "args": shown, "ok": not failed, "result_chars": len(text)}
        if name in ("validate_outline", "build_deck") and text.startswith("{"):
            fields["result"] = json.loads(text)
            fields["ok"] = fields["result"]["status"] == "ok"
        elif failed:
            fields["error"] = text[:300]
        self.write("tool_call", **fields)
        return result

    def called(self, tool, path=None):
        return any(e["event"] == "tool_call" and e["tool"] == tool and e["ok"]
                   and path in (None, e["args"].get("file_path")) for e in self.events)


def make_agent(model, log, run_id, workspace, limits):
    run = f"/runs/{run_id}"
    return create_deep_agent(
        model=model,
        system_prompt=SYSTEM_PROMPT,
        tools=make_tools(workspace),
        skills=["/skills/"],
        backend=FilesystemBackend(root_dir=str(workspace), virtual_mode=True),
        permissions=[  # The first matching rule wins.
            FilesystemPermission(operations=["write"], paths=[f"{run}/*/outline.json"]),
            FilesystemPermission(operations=["write"], paths=["/**"], mode="deny"),
            FilesystemPermission(operations=["read"], paths=[f"{run}/**"]),
            FilesystemPermission(operations=["read"], paths=["/runs/**"], mode="deny"),
        ],
        middleware=[
            ModelCallLimitMiddleware(run_limit=limits["model_calls_per_round"],
                                     thread_limit=limits["model_calls_total"]),
            ToolCallLimitMiddleware(tool_name="validate_outline", run_limit=limits["validate_outline_per_round"]),
            ToolCallLimitMiddleware(tool_name="build_deck", run_limit=limits["build_deck_per_round"]),
            StableHistory(),
            log,
        ],
        checkpointer=InMemorySaver(),
    )


def _read_json(path):
    try:
        return json.loads(path.read_text("utf-8"))
    except (OSError, ValueError):
        return None


def _slides(path):
    outline = _read_json(path)
    slides = outline.get("slides") if isinstance(outline, dict) else None
    return {s.get("id"): s for s in slides if isinstance(s, dict)} if isinstance(slides, list) else {}


def changed_slides(before, after):
    old, new = _slides(before), _slides(after)
    return {"added": [i for i in new if i not in old], "removed": [i for i in old if i not in new],
            "edited": [i for i in new if i in old and new[i] != old[i]]}


def inspect_round(folder, deck_name, workspace):
    """Check the files on disk. What the agent says about them is not used."""
    outline, deck = folder / "outline.json", folder / deck_name
    if not outline.is_file():
        return [Issue(check="file", slide_id=None, message="outline.json was not written")]
    result = validate_file("/" + outline.relative_to(workspace).as_posix(), workspace)
    issues = [Issue(**issue) for issue in result["issues"]]
    if not deck.is_file():
        return issues + [Issue(check="file", slide_id=None, message=f"{deck_name} was not created")]
    spec = _read_json(deck.with_suffix(".spec.json"))
    if spec != _read_json(outline):
        issues.append(Issue(check="file", slide_id=None, message="outline.json changed after the deck was built"))
    slides, _ = check_schema(spec["slides"])
    return issues + check_deck(deck, slides)[1]


def _save(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), "utf-8")


def run(model, workspace=WORKSPACE, limits=LIMITS, run_id=None):
    """Create the deck and return the final report. 'passed' is decided by the checks, never by the model."""
    workspace = Path(workspace).resolve()
    run_id = run_id or datetime.now().strftime("%Y%m%d-%H%M%S")
    run_dir = workspace / "runs" / run_id
    run_dir.mkdir(parents=True)  # Fails if the run exists, so nothing is overwritten.
    log = RunLog(run_dir / "trace.jsonl", limits["seconds_total"])
    agent = make_agent(model, log, run_id, workspace, limits)
    rounds, issues, error, folder = [], [], None, None

    for number in range(limits["repair_rounds"] + 1):
        log.round, previous = number, folder
        folder = run_dir / f"round_{number}"
        folder.mkdir()
        deck_name = f"four_levels_r{number}.pptx"
        paths = {"spec": f"/runs/{run_id}/{folder.name}/outline.json", "output": deck_name}
        if number == 0:
            task = FIRST_TASK.format(**paths)
        else:
            copied = (previous / "outline.json").is_file()
            if copied:
                shutil.copy(previous / "outline.json", folder / "outline.json")
            start = ("ה-outline הקודם כבר הועתק לנתיב החדש; ערכו אותו שם." if copied
                     else "לא נכתב outline בסבב הקודם; כתבו אותו במלואו.")
            task = REPAIR_TASK.format(round=number, total=limits["repair_rounds"], start=start,
                                      issues=json.dumps([i.model_dump() for i in issues], ensure_ascii=False, indent=1),
                                      **paths)
        failed_before = issues
        try:
            agent.invoke({"messages": [("user", task)]}, {"configurable": {"thread_id": run_id}})
        except Exception as problem:  # Recorded in the report; the run then stops as 'error'.
            error = f"{type(problem).__name__}: {str(problem)[:500]}"
            log.write("error", message=error)
        issues = inspect_round(folder, deck_name, workspace)
        rounds.append({
            "round": number,
            "kind": "initial" if number == 0 else "repair",
            "issues_to_fix": [i.model_dump() for i in failed_before],
            "slides_changed": changed_slides(previous / "outline.json", folder / "outline.json") if previous else None,
            "result": "failed" if issues else "ok",
            "issues": [i.model_dump() for i in issues],
        })
        _save(folder / "report.json", rounds[-1])
        log.write("round_checked", result=rounds[-1]["result"], issue_count=len(issues))
        calls = sum(e["event"] == "model_call" for e in log.events)
        if not issues or error or log.timed_out or calls >= limits["model_calls_total"]:
            break

    evidence = {"skill_read": log.called("read_file", SKILL_PATH),
                "outline_written": log.called("write_file"), "build_deck_ok": log.called("build_deck")}
    passed = not issues and not error and all(evidence.values())
    stopped = ("error" if error else "checks passed" if not issues else "time limit" if log.timed_out
               else "model call limit" if calls >= limits["model_calls_total"] else "repair limit")
    model_calls = [e for e in log.events if e["event"] == "model_call"]
    report = {
        "run_id": run_id, "status": "passed" if passed else "error" if error else "failed", "stopped_by": stopped,
        "error": error, "model": getattr(model, "model", type(model).__name__), "limits": limits,
        "deck": f"/runs/{run_id}/{folder.name}/{deck_name}" if (folder / deck_name).is_file() else None,
        "evidence": evidence, "remaining_issues": [i.model_dump() for i in issues],
        "model_calls": len(model_calls), "evaluator_model_calls": 0,  # All checks are plain code.
        "tokens": {key: sum(e[key] for e in model_calls) for key in ("input_tokens", "output_tokens", "cache_read")},
        "seconds": round(time.monotonic() - log.started), "rounds": rounds,
    }
    _save(run_dir / "report.json", report)
    return report


if __name__ == "__main__":
    final = run(make_model())
    print(json.dumps(final, ensure_ascii=False, indent=2))
    sys.exit(final["status"] != "passed")
