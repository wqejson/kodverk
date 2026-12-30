"""Task validation, ownership and state transitions. Called under the registry lock."""

import unicodedata
from datetime import datetime, timezone

from .repository import KodverkError, inspect_tree, replace_missing_base

AGENTS = ("claude", "codex")
RESERVED = ("in_progress", "paused", "review")
FIELDS = {"title", "goal", "agent", "scope", "context", "acceptance", "verify"}


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def clean(value, field):
    if not isinstance(value, str) or not value.strip() or "\0" in value:
        raise KodverkError(f"{field} must be a nonempty string.")
    return value.strip()


def strings(values, field):
    if not isinstance(values, list):
        raise KodverkError(f"{field} must be a list of strings.")
    return list(dict.fromkeys(clean(v, field) for v in values))


def key(path):
    # Conservative across case-insensitive and Unicode-normalizing filesystems.
    return unicodedata.normalize("NFC", path.rstrip("/")).casefold()


def scopes(root, paths):
    result = []
    for path in strings(paths, "scope"):
        parts = path.removesuffix("/").split("/")
        if (any(p.casefold() in ("", ".", "..", ".git") for p in parts)
                or any(c in path for c in "\\*?[]:\n\r\t")):
            raise KodverkError(f"Use literal repository-relative files or directories: {path!r}")
        current = root
        for part in parts:
            current /= part
            if current.is_symlink():
                raise KodverkError(f"Scope crosses a symlink: {path}")
        if current.is_dir() and not path.endswith("/"):
            path += "/"
        result.append(path)
    return list(dict.fromkeys(result))


def create(tasks, root, spec):
    if not isinstance(spec, dict) or set(spec) - FIELDS or "scope" not in spec:
        raise KodverkError("Expected a task object with scope and only supported task fields.")
    title = clean(spec.get("title"), "title")
    agent = spec.get("agent")
    if agent is not None and agent not in AGENTS:
        raise KodverkError("Agent must be claude or codex.")
    task_id = f"KV-{len(tasks) + 1:03}"
    task = {
        "id": task_id, "title": title, "goal": clean(spec.get("goal", title), "goal"),
        "agent": agent, "status": "assigned" if agent else "open",
        "scope": scopes(root, spec["scope"]),
        "context": strings(spec.get("context", []), "context"),
        "acceptance": strings(spec.get("acceptance", [title]), "acceptance") or [title],
        "verify": strings(spec.get("verify", []), "verify"),
        "created": now(), "handoffs": [],
    }
    tasks[task_id] = task
    return task


def check_conflicts(tasks, task):
    for other in tasks.values():
        if other["id"] == task["id"] or other["status"] not in RESERVED:
            continue
        for path in task["scope"]:
            for claimed in other["scope"]:
                a, b = key(path) + "/", key(claimed) + "/"
                if a.startswith(b) or b.startswith(a):
                    raise KodverkError(
                        f"Scope conflict: {path} overlaps {claimed} reserved by "
                        f"{other['id']} ({other['agent']}, {other['status']})."
                    )


def outside(task, snapshot):
    def allowed(path):
        return any(path == p or path.startswith(p.rstrip("/") + "/") for p in task["scope"])
    return [path for path in snapshot["files"] if not allowed(path)]


def require(task, *states):
    if task["status"] not in states:
        raise KodverkError(f"{task['id']} is {task['status']}. Expected {' or '.join(states)}.")


def require_clean(snapshot, args):
    if snapshot["dirty"] and not args.allow_dirty:
        raise KodverkError("Uncommitted changes will be missing from a merge. "
                         "Commit them or explicitly pass --allow-dirty.")


def update(repo, tasks, task, args):
    action = args.command
    if action == "assign":
        require(task, "open", "assigned")
        task.update(agent=args.agent, status="assigned")
    elif action == "start":
        require(task, "assigned", "paused", "review")
        check_conflicts(tasks, task)
        if task["status"] == "assigned":
            repo.start(task, tasks)
        else:
            inspect_tree(task)
        task["status"] = "in_progress"
    elif action == "extend":
        require(task, "open", "assigned", "in_progress", "paused")
        task["scope"] = scopes(repo.root, task["scope"] + args.scope)
        check_conflicts(tasks, task)
    elif action == "cancel":
        require(task, "open", "assigned", *RESERVED)
        task["status"] = "cancelled"
    elif action == "done":
        require(task, "review")
        reviewed = task["handoffs"][-1]["git"]
        snapshot = inspect_tree(task, strict=True, reviewed=reviewed)
        require_clean(snapshot, args)
        if snapshot != reviewed:
            raise KodverkError("Changes since finish. Run start and finish again before acceptance.")
        task["status"] = "done"
    else:
        if action == "transfer":
            require(task, "in_progress", "paused")
            if task["agent"] == args.agent:
                raise KodverkError("Choose a different agent for transfer.")
        else:
            require(task, "in_progress")
        if action == "finish" and args.base is not None:
            replace_missing_base(task, args.base)
        snapshot = inspect_tree(task, strict=action == "finish")
        extra = outside(task, snapshot)
        if action == "finish" and extra:
            raise KodverkError("Outside scope: " + ", ".join(extra))
        if action == "finish":
            require_clean(snapshot, args)
        note = {
            "at": now(), "action": action, "agent": task["agent"], "git": snapshot,
            "summary": clean(args.summary, "summary"),
            "tests": clean(args.tests, "tests"), "remaining": clean(args.remaining, "remaining"),
        }
        if action == "transfer":
            note["to"] = args.agent
            task.update(agent=args.agent, status="in_progress")
        elif action == "pause":
            task["status"] = "paused"
        elif action == "finish":
            task["status"] = "review"
        task["handoffs"].append(note)
    task["updated"] = now()
