#!/usr/bin/env python3
"""Stands in for both clients. It performs what a task's goal says after "DO:"."""

import json
import os
import re
import sys
import time
from pathlib import Path

pictures = []  # Codex's server gets them with the prompt, not as options.
name = Path(sys.argv[0]).name
args = sys.argv[1:]
box = Path(os.environ["FAKE_BOX"])
codex = name == "codex"
assert not any(os.getenv(k) for k in ("OPENAI_API_KEY", "ANTHROPIC_API_KEY"))


server = codex and "app-server" in args
thread = f"t{os.getpid()}"
resumed = args[args.index("--resume") + 1] if "--resume" in args else ""


def out(**data):
    if server and data.get("type") in ("item.started", "item.completed", "turn.completed", "turn.failed", "thread.started"):
        data = as_server(data)
    if data:
        print(json.dumps(data), flush=True)


def spend(*numbers, turn="u1"):
    names = ("inputTokens", "cachedInputTokens", "outputTokens")
    out(method="thread/tokenUsage/updated", params={"threadId": thread, "turnId": turn, "tokenUsage": {
        "total": dict(zip(names, numbers)), "last": dict(zip(names, numbers[3:]))}})


def as_server(data):
    """The same step under the names that Codex's server uses."""
    kind, item = data["type"], dict(data.get("item") or {})
    if kind == "thread.started":
        return None
    if kind.startswith("turn."):
        failed = kind == "turn.failed"
        return {"method": "turn/completed", "params": {"threadId": thread, "turn": {
            "id": "u1", "status": "failed" if failed else "completed", "error": data.get("error")}}}
    names = {"command_execution": "commandExecution", "file_change": "fileChange", "agent_message": "agentMessage"}
    item["type"] = names.get(item["type"], item["type"])
    if item["type"] == "reasoning":
        item["summary"] = [item.pop("text")]
    if item["type"] == "commandExecution":
        item.update(aggregatedOutput=item.pop("aggregated_output"), exitCode=item.pop("exit_code", None))
    if item["type"] == "fileChange":
        item["changes"] = [{**c, "kind": {"type": c["kind"]}} for c in item["changes"]]
    return {"method": kind.replace(".", "/"), "params": {"threadId": thread, "turnId": "u1", "item": item}}


def limits():
    file = box / f"{name}.limits"
    return json.loads(file.read_text()) if file.exists() else {"five": 10, "week": 20}


signed = box / f"{name}.signed-out"
if args[:1] == ["login"] and args[-1] != "status" or args[:2] == ["auth", "login"]:
    (box / "logins.jsonl").open("a").write(json.dumps({"client": name, "args": args, "cwd": os.getcwd()}) + "\n")
    print("open https://example.invalid/?secret=1", flush=True)
    while not (box / f"{name}.approved").exists():
        time.sleep(.05)
    signed.unlink()
    sys.exit()
if args in (["logout"], ["auth", "logout"]):
    signed.touch()
    sys.exit()
if args[:1] == ["mcp"]:
    linked, url = box / f"{name}.notion", "https://mcp.notion.com/mcp"
    with (box / "notion.jsonl").open("a") as calls:
        calls.write(json.dumps({"client": name, "args": args, "cwd": os.getcwd()}) + "\n")
    if args[1] == "login":
        assert sys.stdin.isatty()
        print("https://example.invalid/?secret=1", flush=True)
        while not (box / f"{name}.chosen").exists():
            time.sleep(.05)
        linked.touch()
    elif args[1] == "logout":
        linked.unlink(missing_ok=True)
    elif args[1] == "list":
        print(json.dumps([{"name": "notion", "auth_status": "o_auth" if linked.exists() else "not_logged_in"}]))
    elif args[1] == "get":
        print(f"notion:\n  Status: {'√ Connected' if linked.exists() else '! Needs authentication'}\n  URL: {url}")
    sys.exit()
if signed.exists() and "status" in args:
    print("Not logged in") if codex else out(loggedIn=False, authMethod="none", apiProvider="firstParty")
    sys.exit(1)
if args[-2:] == ["login", "status"]:
    sys.exit(print("Logged in using ChatGPT"))
if args[-3:] == ["auth", "status", "--json"]:
    sys.exit(out(loggedIn=True, authMethod="claude.ai", apiProvider="firstParty", subscriptionType="pro"))
if "app-server" in args:
    for line in sys.stdin:
        data = json.loads(line)
        if data["method"] == "thread/resume" and not (box / data["params"]["threadId"]).exists():
            out(id=data["id"], error={"code": -32600, "message": "no rollout found"})
            sys.exit()
        if data["method"] == "thread/resume":
            resumed = thread = data["params"]["threadId"]
        if data["method"] in ("thread/start", "thread/resume"):
            out(id=data["id"], result={"thread": {"id": thread}})
        elif data["method"] == "turn/start":
            out(id=data["id"], result={"turn": {"id": "u1"}})
            if resumed:  # It repeats the numbers from before.
                spend(900, 800, 70, 300, 200, 10, turn="u0")
            out(method="turn/started", params={"threadId": thread, "turn": {"id": "u1"}})
            spend(1000 + bool(resumed) * 900, 600 + bool(resumed) * 800, 20 + bool(resumed) * 70, 1000, 600, 20)
            break
        elif data["method"] == "model/list":
            out(id=data["id"], result={"data": [{"model": "gpt-x", "displayName": "GPT-9-Sol", "hidden": False}]})
        elif data["method"] == "account/rateLimits/read":
            now = limits()
            out(id=data["id"], result={"rateLimits": {
                "primary": {"usedPercent": now["five"], "windowDurationMins": 300, "resetsAt": now.get("resets", int(time.time()) + 9000)},
                "secondary": {"usedPercent": now["week"], "windowDurationMins": 10080, "resetsAt": 4000000000}}})
    else:
        sys.exit()
    prompt = data["params"]["input"][0]["text"]
    pictures = [part["path"] for part in data["params"]["input"][1:]]
elif "--permission-prompt-tool" in args:
    prompt = json.loads(sys.stdin.readline())["message"]["content"]
elif "--input-format" in args:
    for line in sys.stdin:
        data = json.loads(line)
        now = limits()
        answer = ({"models": [{"value": "default"}, {"value": "opus", "description": "Opus 9 · Best", "displayName": "Opus"}]}
                  if data["request"]["subtype"] == "initialize" else
                  {"subscription_type": "pro", "rate_limits": {
                      "five_hour": {"utilization": now["five"], "resets_at": "2040-01-01T00:00:00.123456+00:00"},
                      "seven_day": {"utilization": now["week"], "resets_at": "2040-01-05T00:00:00+00:00"}}})
        out(type="control_response", response={"subtype": "success", "request_id": data["request_id"], "response": answer})
    sys.exit()
else:
    prompt = sys.stdin.read()
with (box / "calls.jsonl").open("a") as calls:
    calls.write(json.dumps({"client": name, "args": args, "prompt": prompt, "pictures": pictures, "resumed": resumed, "cwd": os.getcwd()}) + "\n")
if resumed and not (box / resumed).exists():
    out(type="result", subtype="error_during_execution", is_error=True, errors=[f"No conversation found with session ID: {resumed}"], usage={"input_tokens": 0})
    sys.exit(1)
session = resumed or thread
first = (box / session).read_text() if resumed else prompt  # What the conversation began with.
(box / session).write_text(first)
if codex:
    out(type="thread.started", thread_id=session)
else:
    out(type="system", subtype="init", session_id=session, model="fake")
    for _ in range(2):  # One answer in two parts, with the same numbers.
        out(type="assistant", message={"id": "a1", "content": [], "usage": {"input_tokens": 100, "cache_creation_input_tokens": 300, "cache_read_input_tokens": 600, "output_tokens": 1}})


denied = []


def think(text):
    if codex:
        out(type="item.completed", item={"id": "r", "type": "reasoning", "text": f"**{text}**"})
    else:
        out(type="assistant", message={"content": [{"type": "thinking", "thinking": text}]})


def write(path, text):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(text)
    full = str(Path(path).absolute())
    if codex:
        out(type="item.completed", item={"id": "f", "type": "file_change", "status": "completed", "changes": [{"path": full, "kind": "add"}]})
    else:
        out(type="assistant", message={"content": [{"type": "tool_use", "id": "w", "name": "Write", "input": {"file_path": full}}]})


def ran(command, output, code=0):
    if codex:
        item = {"id": command, "type": "command_execution", "command": f"/bin/zsh -lc '{command}'", "aggregated_output": "", "status": "in_progress"}
        out(type="item.started", item=item)
        out(type="item.completed", item={**item, "aggregated_output": output, "exit_code": code, "status": "failed" if code else "completed"})
    else:
        out(type="assistant", message={"content": [{"type": "tool_use", "id": command, "name": "Bash", "input": {"command": command}}]})
        out(type="user", message={"content": [{"type": "tool_result", "tool_use_id": command, "content": output, "is_error": bool(code)}]})


def refused(command, why):
    """A step that Claude Code would not run. It lists these again at the end."""
    denied.append({"tool_name": "Bash", "tool_use_id": command, "tool_input": {"command": command}})
    ran(command, why, code=1)


def ask(command, why, name="q1"):
    """Ask to run a command outside the sandbox. True when the person allows it."""
    if codex:
        item = {"id": name, "type": "command_execution", "command": f"/bin/zsh -lc '{command}'", "aggregated_output": "", "status": "in_progress"}
        out(type="item.started", item=item)
        out(method="item/commandExecution/requestApproval", id=7, params={"itemId": name, "command": item["command"], "reason": why})
        yes = next(d for d in map(json.loads, sys.stdin) if d.get("id") == 7)["result"]["decision"] == "accept"
        out(type="item.completed", item={**item, "aggregated_output": "done", "status": "completed" if yes else "declined"})
        return yes
    given = {"command": command, "description": why, "dangerouslyDisableSandbox": True}
    out(type="assistant", message={"content": [{"type": "tool_use", "id": name, "name": "Bash", "input": given}]})
    out(type="control_request", request_id="r-" + name, request={"subtype": "can_use_tool", "tool_name": "Bash", "input": given, "tool_use_id": name})
    answer = json.loads(sys.stdin.readline())["response"]
    assert answer["request_id"] == "r-" + name
    yes = answer["response"]["behavior"] == "allow"
    assert not yes or answer["response"]["updatedInput"] == given
    out(type="user", message={"content": [{"type": "tool_result", "tool_use_id": name, "content": "done" if yes else answer["response"]["message"], "is_error": not yes}]})
    return yes


def change_notion(tool, given):
    """Ask to change Notion. True when the person allows it."""
    if codex:
        out(method="mcpServer/elicitation/request", id=0, params={"serverName": "notion", "mode": "form", "message": "Allow?", "_meta": {
            "codex_approval_kind": "mcp_tool_call", "tool_name": tool, "tool_params": given}})
        return next(d for d in map(json.loads, sys.stdin) if d.get("id") == 0)["result"]["action"] == "accept"
    out(type="control_request", request_id="n1", request={"subtype": "can_use_tool", "tool_name": "mcp__notion__" + tool, "input": given, "tool_use_id": "n"})
    return json.loads(sys.stdin.readline())["response"]["response"]["behavior"] == "allow"


def end(text, structured=None):
    """End a turn. The process stays, as the real clients do until their input closes."""
    if codex:
        out(type="item.completed", item={"id": "m", "type": "agent_message", "text": text})
        out(type="turn.completed", usage={"input_tokens": 1000, "cached_input_tokens": 600, "output_tokens": 20})
    else:
        out(type="result", subtype="success", is_error=False, result=text, structured_output=structured, permission_denials=denied,
            usage={"input_tokens": 100, "cache_creation_input_tokens": 300, "cache_read_input_tokens": 600, "output_tokens": 20})


def finish(text, structured=None):
    end(text, structured)
    sys.exit()


def quit_early(text):
    """End with work left. Returns what Kodverk says next, or "" when it closes the conversation."""
    end(text)
    line = sys.stdin.readline()
    if not line:
        sys.exit()
    data = json.loads(line)
    if not codex:
        return data["message"]["content"]
    assert data["method"] == "turn/start" and data["params"]["threadId"] == thread
    return data["params"]["input"][0]["text"]


def limit():
    (box / f"{name}.limits").write_text(json.dumps({"five": 100, "week": 60}))
    if codex:
        out(type="turn.failed", error={"message": "You've hit your usage limit. Try again later."})
    else:
        out(type="rate_limit_event", rate_limit_info={"status": "rejected", "rateLimitType": "five_hour", "resetsAt": 4000000000})
        out(type="assistant", error="rate_limit", message={"content": []})
        out(type="result", subtype="success", is_error=True, result="You've hit your limit")
    sys.exit(1)


def drop(status=None):
    """The connection is gone, reported the way each real client does."""
    if server:
        out(method="turn/completed", params={"threadId": thread, "turn": {"id": "u1", "status": "failed", "error": {
            "message": "stream disconnected before completion", "codexErrorInfo": {"responseStreamDisconnected": {"httpStatusCode": status}}}}})
    elif codex:
        out(type="turn.failed", error={"message": "stream disconnected before completion"})
    else:
        out(type="assistant", error="server_error", message={"content": []})
        out(type="result", subtype="success", is_error=True, terminal_reason="api_error", api_error_status=status, result="API Error: Connection dropped (ECONNRESET)")
    sys.exit(1)


def once(name):
    """True the first time only."""
    first_time = not (box / name).exists()
    (box / name).touch()
    return first_time


def wait(name):
    while not (box / name).exists():
        time.sleep(.05)


if ("--output-schema" in args or "--json-schema" in args) and prompt.startswith("You review work"):
    # Each review uses the next answer. Without any, the work is fine.
    answers = box / "reviews.json"
    left = json.loads(answers.read_text()) if answers.exists() else []
    now = left.pop(0) if left else {"summary": "It does what was asked.", "problems": []}
    answers.write_text(json.dumps(left))
    if now == "limit":
        limit()
    if now == "drop":
        drop()
    if now == "wait":
        time.sleep(60)
    finish(json.dumps(now), now if isinstance(now, dict) else None)
if "--output-schema" in args or "--json-schema" in args:
    if (box / "drop-plans").exists() and once("dropped-plan") or (box / "drop-all-plans").exists():
        drop()
    if (box / f"{name}.cannot-plan").exists():
        limit()
    plan = json.loads((box / "plan.json").read_text())
    finish(json.dumps(plan), plan)
asked = re.search(r"asks for this change\n(.+?)\n\n", prompt, re.S)
steps = re.search(r"DO: (.*)", asked.group(1) if asked and "DO:" in asked.group(1) else first)
exec(steps.group(1) if steps else "")
finish("Did the work.\n\nRemaining: nothing")
