"""Run a client without a terminal and turn its output into one kind of event log."""

import json
import os
import queue
import re
import signal
import subprocess
import threading
import time
from pathlib import Path

from . import asking, notion, runner
from .files import IMAGES
from .repository import KodverkError

EDIT, CHECKS, NETWORK = "edit", "checks", "network"
PUSHES = 2  # How often an agent that stops early is told to continue.
CONTINUE = ("You stopped with work left. Continue now and finish it. A step that needs permission is not a reason to stop: ask for it, and the "
            "person answers. If a way fails, try another. Skip only what the person refused, what needs files outside this task, or what failed "
            "in three different ways. If only the person can do the rest, change nothing more. End with the same kind of summary, for the whole "
            "task, and a \"Remaining:\" line only for what is still left and why.")
LIMIT = re.compile(r"(usage|rate|session|weekly|5-hour|opus|sonnet) limit|limit reached|out of (extra )?usage", re.I)
DROPPED = re.compile(r"stream disconnected|error sending request|exceeded retry limit, last status: 5|connection (failed|reset|refused)", re.I)  # "codex exec" has only a text.
BROKEN = ("httpConnectionFailed", "responseStreamConnectionFailed", "responseStreamDisconnected", "responseTooManyFailedAttempts", "serverOverloaded", "internalServerError")
LONG = 20_000  # What an agent says or thinks is kept in full, within reason.
OUTPUT = 8_000
WINDOWS = {"five_hour": "five_hour", "seven_day": "weekly"}


# Claude Code's sandbox needs each site named. These serve packages and source code.
SITES = ["*.npmjs.org", "registry.yarnpkg.com", "pypi.org", "files.pythonhosted.org", "github.com",
         "*.github.com", "*.githubusercontent.com", "crates.io", "*.crates.io", "proxy.golang.org",
         "sum.golang.org", "rubygems.org", "*.rubygems.org", "registry.terraform.io", "releases.hashicorp.com"]


def command(agent, model="", perms=(EDIT, CHECKS), writes=True, checks=(), schema=None, git_dir=None, worktree=None, effort="", trusted=(), files=(), use_notion="", resume="", shots=None):
    """The command line for one run. The prompt always goes through standard input. Codex's server is told what to resume by the Worker."""
    writes = writes and EDIT in perms
    if agent == "codex":
        # Images go first: this option takes every value up to the next one. Codex splits it at commas.
        serve = (writes or use_notion == "write") and not schema  # Only its server can ask the person. "codex exec" refuses instead.
        images = [] if serve else [part for file in files if file.suffix.lower() in IMAGES and "," not in str(file) for part in ("-i", str(file))]
        args = [*runner.client("codex"), *(["app-server"] if serve else ["exec", "--json"]), *images,
                "-c", 'forced_login_method="chatgpt"', "-c", f'approval_policy="{"on-request" if serve else "never"}"',
                "-c", f'sandbox_mode="{"workspace-write" if writes else "read-only"}"',
                "-c", 'model_reasoning_summary="auto"']
        if writes:
            network = "true" if NETWORK in perms else "false"
            args += ["-c", f"sandbox_workspace_write.network_access={network}"]
        if model:
            args += ["-c", f'model="{model}"'] if serve else ["-m", model]
        if effort:
            args += ["-c", f'model_reasoning_effort="{effort}"']
        if trusted:
            # The person trusted this folder in Kodverk. For this run only, nothing is saved in Codex.
            folders = ",".join(f'{json.dumps(str(folder))}={{trust_level="trusted"}}' for folder in trusted)
            args += ["-c", f"projects={{{folders}}}"]
        args += notion.codex(use_notion)
        if schema:
            args += ["--output-schema", str(schema)]
        return args if serve else [*args, "-"]
    settings = {"forceLoginMethod": "claudeai"}
    allowed, denied = ["Read", "Grep", "Glob", *(f"Read(/{file.parent}/**)" for file in files)], []
    if writes:
        denied += ["AskUserQuestion", "EnterPlanMode"]  # The person answers permission requests, nothing else.
        # Commands run without asking inside Claude Code's own sandbox. Leaving it takes the person's yes.
        settings["sandbox"] = {"enabled": True, "failIfUnavailable": False,
                               "autoAllowBashIfSandboxed": True, "allowUnsandboxedCommands": True}
        if git_dir:
            settings["sandbox"]["filesystem"] = {"denyWrite": [str(git_dir), str(Path(worktree, ".git"))]}
        if shots:  # On a Mac, /tmp is a link.
            places = sorted({str(shots), os.path.realpath(shots)})
            settings["sandbox"].setdefault("filesystem", {})["allowWrite"] = places
            allowed += [f"Read(/{place}/**)" for place in places]
        if CHECKS in perms:
            allowed += [f"Bash({check})" for check in checks]
    else:
        denied += ["Edit", "Write", "NotebookEdit", "Bash"]
    if NETWORK in perms and not schema:
        allowed += ["WebFetch", "WebSearch"]
        if writes:
            settings["sandbox"]["network"] = {"allowedDomains": SITES}
    else:
        denied += ["WebFetch", "WebSearch"]
    asks = (writes or use_notion == "write") and not schema
    extra, may, never = notion.claude(use_notion)
    allowed += may
    denied += never
    args = [runner.find("claude"), "-p", *extra, "--output-format", "stream-json", "--verbose",
            "--thinking-display", "summarized", "--settings", json.dumps(settings),
            "--permission-mode", "acceptEdits" if writes else "default" if asks else "dontAsk",
            "--allowedTools", *allowed]
    if denied:
        args += ["--disallowedTools", *denied]
    if asks:
        args += ["--input-format", "stream-json", "--permission-prompt-tool", "stdio"]
    if model:
        args += ["--model", model]
    if effort:
        args += ["--effort", effort]
    if resume:
        args += ["--resume", resume]
    if schema:
        args += ["--json-schema", Path(schema).read_text(encoding="utf8")]
    return args


def claude_name(model):
    """Family and version, such as "Opus 5.6". The other texts differ between plans."""
    for name in (model.get("resolvedModel"), model["value"]):
        match = re.match(r"claude-([a-z]+)-(\d+)(?:-(\d{1,2}))?(?:-\d{8})?(?:\[|$)", name or "")
        if match:
            family, major, minor = match.groups()
            return f"{family.title()} {major}" + (f".{minor}" if minor else "")
    return model.get("displayName") or model["value"]


REMEMBER = re.compile(r"^[ \t]*[-*]?[ \t]*\**Remember:\**[ \t]*(.*)$\n?", re.M)


def learned(said):
    """What an agent suggests for the project's memory. Only a suggestion, the person decides."""
    return [text for text in (found.strip().rstrip("*").strip() for found in REMEMBER.findall(said)) if text][:1]


def left(said):
    """The work an agent says it did not do."""
    text = REMEMBER.sub("", said).partition("Remaining:")[2].strip().strip("*").strip()
    return "" if re.match(r"(none|nothing)\b", text, re.I) else text


def answer(parser):
    """What a run with a schema returned. Raises ValueError when that is not JSON."""
    if parser.result is not None:
        return parser.result
    return json.loads(re.sub(r"\A```\w*\n|\n```\Z", "", parser.said))


def short(text, limit=600):
    text = str(text).strip()
    return text if len(text) <= limit else text[:limit - 1] + "…"


def outcome(output):
    """The most telling line of a command's output, usually the last one."""
    lines = [line.strip() for line in plain(output).splitlines() if line.strip()]
    return short(lines[-1], 300) if lines else ""


def plain(output):
    return re.sub(r"\x1b\[[0-9;?]*[A-Za-z]", "", str(output))


def whole(output):
    """The output itself, for the saved log, when one line does not say it all. The end matters most."""
    text = plain(output).strip()
    if len(text) <= 300 and "\n" not in text:
        return {}
    return {"output": text if len(text) <= OUTPUT else "…" + text[-OUTPUT:]}


def unwrap(line):
    """Drop the shell that Codex wraps around each command."""
    match = re.match(r"^(?:/\S*/)?(?:ba|z)?sh -l?c (.+)$", line, re.S)
    if not match:
        return line
    inner = match.group(1)
    if len(inner) > 1 and inner[0] == inner[-1] and inner[0] in "'\"":
        inner = inner[1:-1].replace("'\\''", "'").replace('\\"', '"')
    return inner


class Parser:
    """Translate one client's stream into events. Unknown lines are kept as raw entries."""

    def __init__(self, agent, cwd):
        self.agent, self.cwd = agent, str(cwd)
        self.commands = {}
        self.blocked = set()
        self.refused = set()  # Steps the person said no to. The log already says so.
        self.changes = {}
        self.said = self.session = self.model = self.error = ""
        self.result = None
        self.limited = False
        self.dropped = False  # The connection or the service failed, not the work. Trying again can help.
        self.trouble = None  # Claude: the kind of its last error.
        self.limits = {}
        self.finished = self.ended = False
        self.used = [0, 0]  # Tokens: new ones, and ones the client had in its cache.
        self.steps = {}  # Claude: what each answer read, until a result reports the whole turn.
        self.turns, self.before = set(), None  # Codex counts a whole conversation, also its earlier runs.
        self.size = 0  # How much the conversation held at its last step.

    def tokens(self):
        """Tokens of this run. A run that was cut short did not report all of what it wrote."""
        return {"new": self.used[0] + sum(new for new, _ in self.steps.values()), "cached": self.used[1] + sum(old for _, old in self.steps.values())}

    def count_claude(self, usage, name=None):
        new = (usage.get("input_tokens") or 0) + (usage.get("cache_creation_input_tokens") or 0)
        old = usage.get("cache_read_input_tokens") or 0
        if name:
            self.steps[name] = (new, old)  # One answer comes in several parts with the same numbers.
            self.size = new + old
        else:
            self.steps = {}
            self.used = [self.used[0] + new + (usage.get("output_tokens") or 0), self.used[1] + old]

    def count_codex(self, given):
        if given["turnId"] not in self.turns:
            return  # After a resume it repeats the numbers of the run before.
        total, last = given["tokenUsage"]["total"], given["tokenUsage"]["last"]
        names = ("inputTokens", "cachedInputTokens", "outputTokens")
        self.before = self.before or [total[n] - last[n] for n in names]
        read, old, wrote = (total[n] - was for n, was in zip(names, self.before))
        self.used, self.size = [read - old + wrote, old], last["inputTokens"]

    def path(self, name):
        name = str(name)
        for root in {self.cwd, os.path.realpath(self.cwd)}:
            if name.startswith(root + os.sep):
                return name[len(root) + 1:]
        return name

    def feed(self, line):
        line = line.strip()
        if not line:
            return []
        try:
            data = json.loads(line)
        except ValueError:
            data = None
        if not isinstance(data, dict):
            return [{"kind": "raw", "text": short(line)}]
        try:
            if self.agent == "codex":
                return self.codex_server(data) if "method" in data or "id" in data else self.codex(data)
            return self.claude(data)
        except (AttributeError, KeyError, TypeError, ValueError):
            return [{"kind": "raw", "text": short(line)}]

    def fail(self, message):
        self.ended = True
        self.error = short(message or "The client stopped without saying why.")
        self.limited = self.limited or bool(LIMIT.search(self.error))
        return [{"kind": "error", "text": self.error}]

    def say(self, text):
        self.said = text.strip()
        return [{"kind": "said", "text": short(text, LONG)}] if self.said else []

    def codex(self, data):
        kind = data.get("type", "")
        if kind == "thread.started":
            self.session = data.get("thread_id", "")
        elif kind == "turn.completed":
            self.finished = True
            usage = data.get("usage") or {}
            old = usage.get("cached_input_tokens") or 0
            self.used = [(usage.get("input_tokens") or 0) - old + (usage.get("output_tokens") or 0), old]
        elif kind == "turn.failed":
            events = self.fail((data.get("error") or {}).get("message"))
            self.dropped = not self.limited and bool(DROPPED.search(self.error))
            return events
        elif kind == "error":
            # Codex also reports each reconnect attempt this way, so it is not final.
            self.error = short(data.get("message", ""))
            return [{"kind": "note", "text": self.error}]
        elif kind in ("item.started", "item.completed"):
            return self.codex_item(data["item"], kind == "item.completed")
        elif kind not in ("turn.started", "item.updated"):
            return [{"kind": "raw", "text": short(json.dumps(data))}]
        return []

    def codex_server(self, data):
        """The server that can ask questions sends the same steps as "codex exec" under other names."""
        method, given = data.get("method", ""), data.get("params") or {}
        if "error" in data and "id" in data:
            return self.fail(data["error"].get("message"))
        if method in ("item/started", "item/completed"):
            item = given["item"]
            kind = item["type"]
            if kind == "commandExecution":
                item = {**item, "type": "command_execution", "aggregated_output": item.get("aggregatedOutput") or "", "exit_code": item.get("exitCode")}
            elif kind == "fileChange":
                self.changes[item["id"]] = [change["path"] for change in item["changes"]]
                item = {**item, "type": "file_change", "changes": [{"path": c["path"], "kind": c["kind"]["type"]} for c in item["changes"]]}
            elif kind == "reasoning":
                item = {**item, "text": "\n\n".join(item.get("summary") or [])}
            else:
                item = {**item, "type": {"agentMessage": "agent_message", "webSearch": "web_search", "mcpToolCall": "mcp_tool_call"}.get(kind, kind)}
            return self.codex_item(item, method == "item/completed")
        if method == "turn/started":
            self.turns.add(given["turn"]["id"])
        if method == "thread/tokenUsage/updated":
            self.count_codex(given)
        if method == "error" and given.get("willRetry"):
            return [{"kind": "note", "text": short(given["error"]["message"])}]
        if method == "turn/completed":
            turn = given["turn"]
            if turn["status"] == "completed":
                self.finished = True
                return []
            problem = turn.get("error") or {}
            self.limited = self.limited or problem.get("codexErrorInfo") == "usageLimitExceeded"
            events, why = self.fail(problem.get("message")), problem.get("codexErrorInfo")
            code = next(iter(why.values()), None) if isinstance(why, dict) else None
            code = code.get("httpStatusCode") if isinstance(code, dict) else None
            self.dropped = not self.limited and (next(iter(why), "") if isinstance(why, dict) else why) in BROKEN and (code is None or code == 408 or code >= 500)
            return events
        return []

    def codex_item(self, item, done):
        kind = item.get("type")
        if item.get("status") == "declined" or item.get("id") in self.refused:
            return []
        if kind == "imageView":
            return [{"kind": "read", "text": self.path(item["path"])}] if done else []
        if kind == "command_execution":
            events = []
            if item["id"] not in self.commands:
                self.commands[item["id"]] = True
                events.append({"kind": "ran", "text": short(unwrap(item["command"]))})
            if done:
                code = item.get("exit_code")
                bad = item.get("status") == "failed" or bool(code)
                text = outcome(item.get("aggregated_output", ""))
                if bad:
                    text = stumble(text, code)
                events.append({"kind": "result", "text": text or "Finished", "ok": not bad,
                               **whole(item.get("aggregated_output", ""))})
            return events
        if not done:
            return []
        if kind == "reasoning":
            return [{"kind": "thinking", "text": short(item["text"].replace("**", ""), LONG)}] if item["text"].strip() else []
        if kind == "agent_message":
            return self.say(item["text"])
        if kind == "file_change":
            ok = item.get("status") != "failed"
            return [{"kind": "changed", "text": self.path(change["path"]), "ok": ok,
                     "how": {"add": "Write", "delete": "Delete"}.get(change.get("kind"), "Edit")}
                    for change in item["changes"]]
        if kind == "web_search":
            return [{"kind": "used", "text": f"Searched the web for {short(item['query'], 200)}"}]
        if kind in ("mcp_tool_call", "tool_call"):
            if item.get("tool") == "exec" and not item.get("server"):
                return []  # Repeats a command that is already in the log.
            if item.get("server") == "notion":
                return [{"kind": "used", "text": notion.step(item.get("tool") or "")}]
            return [{"kind": "used", "text": " ".join(filter(None, ["Used", item.get("server"), item.get("tool")]))}]
        if kind == "error":
            return [{"kind": "note", "text": short(item["message"])}]
        return []

    def claude(self, data):
        kind = data.get("type")
        if data.get("parent_tool_use_id") and kind in ("assistant", "user"):
            return []  # A helper it started. Its own summary comes back as a result.
        if kind == "system" and data.get("subtype") == "init":
            self.session, self.model = data.get("session_id", ""), data.get("model", "")
        elif kind == "assistant":
            if data.get("error"):
                self.limited, self.trouble = self.limited or data["error"] == "rate_limit", data["error"]
                return []  # The result line repeats it.
            if data["message"].get("usage") and data["message"].get("id"):
                self.count_claude(data["message"]["usage"], data["message"]["id"])
            events = []
            for block in data["message"]["content"]:
                events += self.claude_block(block)
            return events
        elif kind == "user":
            content = data["message"]["content"]
            events = []
            for block in content if isinstance(content, list) else []:
                if block.get("type") == "tool_result":
                    events += self.claude_result(block)
            return events
        elif kind == "rate_limit_event":
            info = data["rate_limit_info"]
            for source, part in (info.get("unifiedWindows") or {}).items():
                if source in WINDOWS and part.get("utilization") is not None:
                    self.limits[WINDOWS[source]] = {"used": round(part["utilization"] * 100, 1), "resets": part.get("resetsAt")}
            window = WINDOWS.get(info.get("rateLimitType"))
            if info.get("status") == "rejected" and not info.get("isUsingOverage"):
                self.limited = True
            if window and (window not in self.limits or info.get("status") == "rejected"):
                used = info.get("utilization")
                if used is None and info.get("status") == "rejected":
                    used = 1
                self.limits[window] = {"used": round(used * 100, 1) if used is not None else None,
                                       "resets": info.get("resetsAt")}
        elif kind == "result":
            self.finished, self.ended = not data.get("is_error"), True
            self.result = data.get("structured_output")
            if data.get("usage"):
                self.count_claude(data["usage"])
            if data.get("is_error"):
                events, code = self.fail(data.get("result") or "; ".join(data.get("errors") or []) or data.get("subtype")), data.get("api_error_status")
                self.dropped = (not self.limited and data.get("terminal_reason") == "api_error" and self.trouble in (None, "server_error", "overloaded", "unknown")
                                and (code is None or code == 408 or code >= 500))
                return events
            if data.get("result"):
                self.said = str(data["result"]).strip()
            events = []
            for item in data.get("permission_denials") or []:
                if item.get("tool_use_id") in self.blocked | self.refused:
                    continue  # Its own step in the log already says so.
                what, tool = item.get("tool_input") or {}, item.get("tool_name") or ""
                what = notion.step(tool) if tool.startswith(notion.TOOLS) else what.get("command") or what.get("file_path") or what.get("url") or tool
                events.append({"kind": "note", "text": f"Not allowed, so it was skipped: {short(self.path(what), 300)}"})
            if self.blocked and self.finished:
                events.append({"kind": "note", "text": "The agent carried on without the steps that were not allowed"})
            return events
        return []

    def claude_block(self, block):
        kind = block.get("type")
        if kind == "thinking":
            text = block.get("thinking", "").strip()
            return [{"kind": "thinking", "text": short(text, LONG)}] if text else []
        if kind == "text":
            return self.say(block["text"])
        if kind != "tool_use":
            return []
        name, given = block["name"], block.get("input") or {}
        if name == "Bash":
            self.commands[block["id"]] = True
            return [{"kind": "ran", "text": short(given.get("command", ""))}]
        if name == "Read":
            return [{"kind": "read", "text": self.path(given.get("file_path", ""))}]
        if name in ("Grep", "Glob"):
            return [{"kind": "used", "text": f"Searched for {short(given.get('pattern', ''), 200)}"}]
        if name in ("Edit", "MultiEdit", "Write", "NotebookEdit"):
            self.commands[block["id"]] = False
            return [{"kind": "changed", "how": "Write" if name == "Write" else "Edit",
                     "text": self.path(given.get("file_path") or given.get("notebook_path") or "")}]
        if name in ("StructuredOutput", "TodoWrite", "ToolSearch") or name.startswith("Task"):
            return []
        return [{"kind": "used", "text": notion.step(name) if name.startswith(notion.TOOLS) else f"Used {name}"}]

    def claude_result(self, block):
        shell = self.commands.get(block.get("tool_use_id"))
        bad = bool(block.get("is_error"))
        if block.get("tool_use_id") in self.refused:
            return []
        if shell is None or (not shell and not bad):
            return []
        content = block.get("content") or ""
        if isinstance(content, list):
            content = "\n".join(part.get("text", "") for part in content if part.get("type") == "text")
        content = re.sub(r"</?tool_use_error>", "", content)
        text = outcome(content)
        if bad and not_allowed(content, shell):
            self.blocked.add(block.get("tool_use_id"))
            return [{"kind": "result", "blocked": True, "text": f"Not allowed, so it did not run: {text}", **whole(content)}]
        if bad and shell:
            code = re.match(r"\s*Exit code (\d+)\s*", content)
            text = stumble(outcome(content[code.end():] if code else content), code and code.group(1))
        elif bad:
            text = f"Failed: {text}" if text else "Failed"
        return [{"kind": "result", "ok": not bad, **whole(content), "text": text or "Finished"}]


def stumble(text, code):
    """A command that did not end with 0. Often only a search that found nothing, so the last line is not called the reason."""
    ended = f"Ended with exit code {code}" if code else "Did not finish"
    return f"{ended}. Last line: {text}" if text else ended


def not_allowed(content, shell):
    """Claude Code refused a step, because nobody can approve it here. A command that ran and failed starts with its exit code."""
    if shell and content.lstrip().startswith("Exit code"):
        return False
    return bool(re.search(r"requires? approval|before it runs|haven't granted|permission to use|was blocked", content))


def stop_group(process, patient=True):
    """End a process and everything in its group, politely at first."""
    steps = ((signal.SIGINT, 5), (signal.SIGTERM, 3)) if patient else ()
    for number, wait in steps:
        if process.poll() is not None:
            break
        try:
            os.killpg(process.pid, number)
            process.wait(timeout=wait)
        except (ProcessLookupError, subprocess.TimeoutExpired):
            pass
    try:
        os.killpg(process.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        pass
    process.wait()


class Worker:
    """One headless run in its own process group."""

    def __init__(self, agent, args, prompt, cwd, started=None, files=(), writes=True, resume=""):
        self.parser = Parser(agent, cwd)
        self.stopped = False
        self.agent, self.cwd, self.prompt, self.files = agent, str(cwd), prompt, files
        self.serves = "app-server" in args  # Codex, able to ask
        self.asks = self.serves or "--permission-prompt-tool" in args
        self.writes = writes  # When off, only a change in Notion can be asked for.
        self.thread, self.resume = "", resume
        self.pushes = []  # How many steps the log had each time it was told to continue.
        self.questions = {}  # request ID -> what the client sent
        self.writing = threading.Lock()
        self.process = subprocess.Popen(args, cwd=cwd, env=runner.client_environment(),
                                        stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                        stderr=subprocess.PIPE, start_new_session=True)
        self.lines = queue.Queue()
        self.complaints = []
        if started:
            started(self.process.pid)
        for target in (self.begin, self.read_output, self.read_errors):
            threading.Thread(target=target, daemon=True).start()

    def begin(self):
        if self.serves:
            self.send({"id": 1, "method": "initialize", "params": {"clientInfo": {"name": "kodverk", "title": "Kodverk", "version": "1"}}},
                      {"method": "initialized"},
                      {"id": 2, "method": "thread/resume" if self.resume else "thread/start", "params": {
                          **({"threadId": self.resume, "excludeTurns": True} if self.resume else {}), "cwd": self.cwd, "sandbox": "workspace-write" if self.writes else "read-only", "approvalPolicy": "on-request"}})
        elif self.asks:
            self.send({"type": "user", "message": {"role": "user", "content": self.prompt}})
        else:
            self.write(self.prompt)
            self.finish_input()

    def turn(self, text, pictures=()):
        self.send({"id": 3, "method": "turn/start", "params": {"threadId": self.thread, "input": [{"type": "text", "text": text}, *pictures]}})

    def push_on(self, steps):
        """An agent that stops with work left is told to continue, in the same conversation, so it reads nothing twice."""
        parser = self.parser
        if not (self.asks and self.writes and parser.finished and left(parser.said)) or self.stopped or len(self.pushes) == PUSHES:
            return False
        if self.pushes and steps == self.pushes[-1]:
            return False  # The last push led to nothing new.
        self.pushes.append(steps)
        parser.finished = parser.ended = False
        if self.serves:
            self.turn(CONTINUE)
        else:
            self.send({"type": "user", "message": {"role": "user", "content": CONTINUE}})
        return True

    def write(self, text):
        try:
            with self.writing:
                self.process.stdin.write(text.encode("utf8"))
                self.process.stdin.flush()
        except (OSError, ValueError):
            pass  # It exited early. Its error is reported instead.

    def send(self, *messages):
        self.write("".join(json.dumps(message) + "\n" for message in messages))

    def finish_input(self):
        try:
            with self.writing:
                self.process.stdin.close()
        except OSError:
            pass

    def question(self, line):
        """Handle what the client asks of Kodverk. None when the line is an ordinary step."""
        if not self.asks:
            return None
        try:
            data = json.loads(line)
            if self.agent == "codex":
                return self.codex_question(data)
            if data.get("type") == "control_cancel_request":
                return self.withdrawn(data.get("request_id"))
            if data.get("type") != "control_request":
                return None
            asked, name = data["request"], data["request_id"]
            if asked.get("subtype") != "can_use_tool":
                self.send({"type": "control_response", "response": {"subtype": "error", "request_id": name, "error": "Not supported"}})
                return []
            given, tool = asked["input"], asked["tool_name"]
            shell = tool == "Bash"
            if tool.startswith(notion.TOOLS):
                return self.ask_person(name, {"tool": asked.get("tool_use_id"), "input": given}, "notion",
                                       f"{notion.action(tool)}\n{notion.details(given)}", "")
            text = given.get("command") if shell else given.get("file_path") or given.get("url") or json.dumps(given, ensure_ascii=False)
            what = "command" if shell else "file" if tool in ("Edit", "MultiEdit", "Write", "NotebookEdit") else "other"
            why = given.get("description") if shell else asked.get("decision_reason")
            return self.ask_person(name, {"tool": asked.get("tool_use_id"), "input": given}, what, text, why)
        except (AttributeError, KeyError, TypeError, ValueError):
            return None

    def codex_question(self, data):
        method, name, given = data.get("method"), data.get("id"), data.get("params") or {}
        if method is None and name == 2 and "result" in data:
            pictures = [{"type": "localImage", "path": str(file)} for file in self.files if file.suffix.lower() in IMAGES]
            self.thread = self.parser.session = data["result"]["thread"]["id"]
            self.turn(self.prompt, pictures)
            return []
        if method == "serverRequest/resolved":
            return self.withdrawn(given.get("requestId"))
        if method is None or name is None:
            return [] if method is None and "result" in data else None
        if method == "item/commandExecution/requestApproval":
            host = (given.get("networkApprovalContext") or {}).get("host")
            return self.ask_person(name, {"tool": given["itemId"]}, "network" if host else "command",
                                   host or unwrap(given.get("command") or ""), given.get("reason"))
        if method == "item/fileChange/requestApproval":
            names = self.parser.changes.get(given["itemId"]) or [given.get("grantRoot") or "Files outside its folder"]
            return self.ask_person(name, {"tool": given["itemId"]}, "file", "\n".join(names), given.get("reason"))
        if method == "item/permissions/requestApproval":
            self.send({"id": name, "result": {"permissions": {}}})  # One command at a time, never a wider sandbox.
        elif method == "mcpServer/elicitation/request":
            call = given.get("_meta") or {}
            if given.get("serverName") == "notion" and call.get("codex_approval_kind") == "mcp_tool_call":
                return self.ask_person(name, {"tool": None, "notion": True}, "notion",
                                       f"{notion.action(call['tool_name'])}\n{notion.details(call.get('tool_params'))}", "")
            self.send({"id": name, "result": {"action": "decline"}})
        else:
            self.send({"id": name, "error": {"code": -32601, "message": "Nobody can answer this here."}})
        return []

    def ask_person(self, name, kept, what, text, why):
        self.questions[name] = kept
        if not self.writes and what != "notion":
            self.answer(str(name), False)
            return []
        plain = what == "command" and asking.opens_only_a_browser(text, self.cwd)
        return [{"kind": "asked", "id": str(name), "what": what, "text": asking.visible(text, 20000 if what == "notion" else 4000), "why": asking.visible(why or "", 600), "browser": plain}]

    def withdrawn(self, name):
        return [{"kind": "withdrawn", "id": str(name)}] if self.questions.pop(name, None) else []

    def answer(self, asked, yes):
        """Pass on the person's answer to one question."""
        name = next((n for n in self.questions if str(n) == asked), None)
        kept = self.questions.pop(name, None)
        if kept is None:
            return False
        if not yes and kept["tool"]:
            self.parser.refused.add(kept["tool"])
        if kept.get("notion"):
            self.send({"id": name, "result": {"action": "accept", "content": {}} if yes else {"action": "decline"}})
        elif self.agent == "codex":
            self.send({"id": name, "result": {"decision": "accept" if yes else "decline"}})
        else:
            answer = ({"behavior": "allow", "updatedInput": kept["input"]} if yes else
                      {"behavior": "deny", "message": "The person did not allow this. Find another way, or finish without it and say so."})
            self.send({"type": "control_response", "response": {"subtype": "success", "request_id": name, "response": answer}})
        return True

    def read_output(self):
        with self.process.stdout as output:
            for line in output:
                self.lines.put(line.decode("utf8", "replace"))
        self.lines.put(None)

    def read_errors(self):
        with self.process.stderr as output:
            for line in output:
                self.complaints = [*self.complaints[-19:], line.decode("utf8", "replace").strip()]

    def events(self):
        ended = None
        steps = 0
        while True:
            try:
                line = self.lines.get(timeout=.5)
            except queue.Empty:
                # A background process can keep the pipe open after the client is gone.
                if self.process.poll() is not None:
                    ended = ended or time.monotonic()
                    if time.monotonic() - ended > 2:
                        break
                continue
            if line is None:
                break
            asked = self.question(line)
            if asked is not None:
                yield from asked
                continue
            for event in self.parser.feed(line):
                steps += event["kind"] in ("ran", "changed", "used")
                yield event
            if self.push_on(steps):
                yield {"kind": "note", "text": "It stopped with work left, so Kodverk told it to continue"}
            elif self.asks and (self.parser.finished or self.parser.ended):
                self.finish_input()  # It would wait for another message.
        if self.process.poll() is None:
            try:
                self.process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                pass
        stop_group(self.process, patient=False)
        if not self.stopped and not self.parser.finished and not self.parser.error:
            reason = next((line for line in reversed(self.complaints) if line), "")
            yield from self.parser.fail(reason)

    def stop(self):
        self.stopped = True
        stop_group(self.process)


def ask(agent, messages, wanted, cwd, timeout=20):
    """Exchange JSON lines with a client that answers without calling a model."""
    if agent == "codex":
        args = [*runner.client("codex"), "app-server"]
    else:
        args = [*runner.client("claude"), "-p", "--input-format", "stream-json",
                "--output-format", "stream-json", "--verbose", "--setting-sources", "user"]
    process = subprocess.Popen(args, cwd=cwd, env=runner.client_environment(), stdin=subprocess.PIPE,
                               stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, start_new_session=True)
    timer = threading.Timer(timeout, lambda: stop_group(process, patient=False))
    timer.start()
    answers = {}
    try:
        process.stdin.write("".join(json.dumps(m) + "\n" for m in messages).encode())
        process.stdin.flush()
        for line in process.stdout:
            try:
                data = json.loads(line)
            except ValueError:
                continue
            if agent == "codex":
                key, value = data.get("id"), data.get("result")
            elif data.get("type") == "control_response":
                reply = data["response"]
                key, value = reply.get("request_id"), reply.get("response")
            else:
                continue
            if key in wanted:
                answers[key] = value
            if len(answers) == len(wanted):
                break
    except (OSError, KeyError, AttributeError):
        pass
    finally:
        timer.cancel()
        stop_group(process, patient=False)
        for pipe in (process.stdin, process.stdout):
            try:
                pipe.close()
            except OSError:
                pass
    return answers


def seconds(value):
    if isinstance(value, str):
        from datetime import datetime
        try:
            return int(datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp())
        except ValueError:
            return None
    return value


def account(agent, cwd):
    """Models and limits as the client itself reports them. Neither uses the plan."""
    if agent == "codex":
        info = {"clientInfo": {"name": "kodverk", "title": "Kodverk", "version": "0.2.0"}, "capabilities": None}
        got = ask(agent, [{"id": 1, "method": "initialize", "params": info}, {"method": "initialized"},
                          {"id": 2, "method": "model/list", "params": {}},
                          {"id": 3, "method": "account/rateLimits/read", "params": {}}], {2, 3}, cwd)
        models = [{"id": m["model"], "name": re.sub(r"^(GPT-[\d.]+)-", r"\1 ", m["displayName"])}
                  for m in (got.get(2) or {}).get("data", []) if not m.get("hidden")]
        limits = {}
        current = (got.get(3) or {}).get("rateLimits") or {}
        for name in ("primary", "secondary"):
            window = current.get(name)
            if window:
                key = "weekly" if (window.get("windowDurationMins") or 0) > 1440 or (
                    window.get("windowDurationMins") is None and name == "secondary") else "five_hour"
                limits[key] = {"used": window["usedPercent"], "resets": window.get("resetsAt")}
        return {"models": models, "limits": limits, "plan": current.get("planType")}
    request = lambda key, body: {"type": "control_request", "request_id": key, "request": body}
    got = ask(agent, [request("models", {"subtype": "initialize"}),
                      request("usage", {"subtype": "get_usage", "skip_behaviors": True})],
              {"models", "usage"}, cwd)
    models = []
    for m in (got.get("models") or {}).get("models", []):
        if m["value"] != "default":
            name = claude_name(m)
            if name not in [known["name"] for known in models]:
                models.append({"id": m["value"], "name": name})
    usage = got.get("usage") or {}
    limits = {}
    for source, key in WINDOWS.items():
        window = (usage.get("rate_limits") or {}).get(source)
        if window and window.get("utilization") is not None:
            limits[key] = {"used": window["utilization"], "resets": seconds(window.get("resets_at"))}
    return {"models": models, "limits": limits, "plan": usage.get("subscription_type")}
