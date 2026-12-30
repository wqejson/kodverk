"""Plan a goal, run agents side by side, check their work and merge it on this computer."""

import copy
import fcntl
import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
from argparse import Namespace
from pathlib import Path

from . import asking, prompts, runner, tasks, workers
from .files import Files
from .repository import KodverkError, Repository, dependencies, git, ignored, inspect_tree, record_client, survivor
from .store import Log, Store, model_name, order, skills

CHECK_TIMEOUT = 15 * 60
COPY_TIMEOUT = 5 * 60
REVIEW_TIMEOUT = 10 * 60
# Continuing a conversation reads all of it again. That is cheap while the client still has it in its cache, or when it is short.
CACHED, SHORT = 60 * 60, 50_000
# Seconds to wait after each lost connection in a row. The clients already retried by themselves for a few minutes at most.
WAITS, QUICK, DROPS = (10, 30, 60, 120, 300), (5, 20), 10
REPEATS = 2  # Rounds in a row that left the same problem. After that the person decides, not the agents.
WORK = ("ran", "changed", "read", "used", "said", "thinking")
MANAGER = "manager"
COMMON = ("node", "npm", "npx", "python3", "pytest", "docker", "terraform", "kubectl", "go", "cargo", "tidy")  # Tools plans like to check with.
FIVE_HOURS, WEEKLY = "five_hour", "weekly"
OTHER = {"claude": "codex", "codex": "claude"}
WINDOW_NAMES = {FIVE_HOURS: "5-hour", WEEKLY: "weekly"}


WANTS = {"command": "Run outside its sandbox: {}", "file": "Change files outside its folder: {}", "network": "Connect to {}", "notion": "In Notion: {}", "other": "Use {}"}


def note(action, **values):
    defaults = dict(command=action, summary="Unknown", tests="Unknown", remaining="Unknown",
                    base=None, allow_dirty=False)
    return Namespace(**{**defaults, **values})


class Wait:
    """Stands where a worker would, so that waiting can be stopped the same way."""

    def __init__(self):
        self.stopped, self.event = False, threading.Event()

    def stop(self):
        self.stopped = True
        self.event.set()

    def over(self, seconds):
        """True once the time passed, False when someone stopped it."""
        self.event.wait(seconds)
        return not self.stopped


class Engine:
    def __init__(self, directory="."):
        self.repo = Repository(directory)
        if not self.repo.registry.is_file():
            raise KodverkError("Run 'kodverk init' in this project first.")
        # Kept open for as long as the app runs, so a second one cannot start work.
        self.only = (self.repo.state / "app.lock").open("a")
        try:
            fcntl.flock(self.only, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise KodverkError("Kodverk is already open for this project. Use that window, or stop it first.") from None
        self.store = Store(self.repo)
        self.log = Log(self.repo)
        self.files = Files(self.repo)
        self.lock = threading.RLock()
        self.merging = threading.Lock()
        self.runs = {}  # task ID -> Worker, or None while it is being prepared
        self.busy = {}  # agent ID -> task ID
        self.checking = set()  # tasks whose checks run right now
        self.reviewing = {}  # task ID -> the client that reads its changes right now
        self.retrying = {}  # task ID -> when it tries again after a lost connection
        self.notion = set()  # clients that are connected to Notion
        self.asks = {}  # task ID -> questions that wait for the person, by request ID
        self.free = False  # The person allowed every request until this project closes. Never saved.
        self.halting = set()  # tasks the person stopped between two steps
        self.planning = None
        self.signed_out = set()  # clients that cannot work until the person signs in
        self.on_change = lambda: None
        self.models = {"claude": [], "codex": []}
        self.version = 0
        self.changed = threading.Condition()
        self.wake = threading.Event()
        self.closed = False
        self.threads = []
        self.recover()

    # Small helpers

    def touch(self):
        with self.changed:
            self.version += 1
            self.changed.notify_all()
        self.on_change()
        self.wake.set()

    def tasks(self):
        with self.repo.transaction(readonly=True) as registry:
            return registry

    def task(self, task_id):
        task = self.tasks().get(task_id)
        if not task or not task.get("app"):
            raise KodverkError("That task no longer exists.")
        return task

    def change(self, task_id, **values):
        with self.repo.transaction() as registry:
            registry[task_id].update(values)
        self.touch()

    def act(self, task_id, args, **values):
        """One lifecycle step from tasks.py plus the app's own fields, saved together."""
        with self.repo.transaction() as registry:
            task = registry[task_id]
            tasks.update(self.repo, registry, task, args)
            task.update(values)
            return copy.deepcopy(task)

    def record(self, task_id, agent_id, kind, text, **extra):
        self.log.add(task_id, agent_id, {"kind": kind, "text": text, **extra})
        self.touch()

    def spawn(self, target, *args):
        thread = threading.Thread(target=target, args=args, daemon=True)
        self.threads = [t for t in self.threads if t.is_alive()] + [thread]
        thread.start()

    def recover(self):
        """Tasks from a previous session show as stopped, never as working."""
        with self.repo.transaction() as registry:
            for task in registry.values():
                if not task.get("app"):
                    continue
                task["queued"] = False
                if task["status"] == "in_progress":
                    self.end_leftover(task["id"])
                    try:
                        tasks.update(self.repo, registry, task, note("pause"))
                    except KodverkError:
                        task["status"] = "paused"  # Its folder is gone. Say so when it starts.
                    task["stop"] = {"why": "closed", "text": "Kodverk was closed while it worked."}
        for turn in self.turns("planning"):
            turn.update(state="failed", error="Kodverk was closed while it planned this.")
        self.files.forget_unsent([self.store.data["goals"], registry])
        self.store.save()

    def end_leftover(self, task_id):
        path = self.repo.state / f"{task_id}.run.lock"
        if not path.exists():
            return
        with path.open("a+") as lock:
            pid = survivor(lock)
            if pid:
                try:
                    if os.getpgid(pid) == pid:
                        os.killpg(pid, 15)
                        time.sleep(1)
                        os.killpg(pid, 9)
                except (ProcessLookupError, PermissionError):
                    pass

    def branch(self):
        """The branch that is checked out, read for every change on the page, so without starting Git."""
        try:
            self.head = getattr(self, "head", None) or self.repo.root / git(self.repo.root, "rev-parse", "--git-path", "HEAD")
            text = self.head.read_text(encoding="utf8").strip()
        except (OSError, UnicodeDecodeError):
            text = ""
        if re.fullmatch(r"[0-9a-f]{40,64}", text):
            return ""
        if text.startswith("ref: refs/heads/") and text != "ref: refs/heads/.invalid":
            return text.removeprefix("ref: refs/heads/")
        return git(self.repo.root, "branch", "--show-current")

    # Goal and plan

    def turns(self, state):
        return [t for g in self.store.data["goals"] for t in g["turns"] if t["state"] == state]

    def plan(self, text, files=()):
        """The person's next message in the open goal. The manager answers it, usually with a plan."""
        text = tasks.clean(text, "Your message")
        files = self.files.chosen(list(files))
        with self.lock:
            if self.turns("planning"):
                raise KodverkError("The manager is still planning. Wait for it, or stop it first.")
            manager = dict(self.store.data["manager"])
            if manager["client"] in self.signed_out:
                raise KodverkError(f"{runner.NAMES[manager['client']]} is not signed in. Sign in under Folder and accounts, or choose another manager on the Goal page.")
            if self.blocked(manager["client"]):
                other = self.other_manager(manager)
                if not other:
                    raise KodverkError(f"{runner.NAMES[manager['client']]} is out of limit, and {runner.NAMES[OTHER[manager['client']]]} cannot plan now either. "
                                     "Try again after a reset.")
                manager = other
            goal = self.store.goal()
            if goal["turns"] and goal["turns"][-1]["state"] == "failed" and goal["turns"][-1]["text"] == text:
                goal["turns"].pop()  # Trying again replaces the attempt that failed.
            earlier = prompts.earlier(goal["turns"], self.tasks())
            turn = self.store.add_turn(goal, text, "planning")
            turn.update(files=files, instead=manager.get("instead", ""), planner=manager["client"])
            self.store.save()
        self.spawn(self.make_plan, goal, turn, earlier, manager)
        self.touch()

    def other_manager(self, manager):
        """The other plan, when it can stand in for a manager that is out of limit. The person's own choice stays as it is."""
        other = OTHER[manager["client"]]
        if manager.get("instead") or other in self.signed_out or self.blocked(other):
            return None
        return {**manager, "client": other, "model": "", "instead": manager["client"]}

    def make_plan(self, goal, turn, earlier, manager, drops=0):
        error, reply, drafts, hires, remember = "", "", [], [], []
        client = manager["client"]
        log = plan_log(goal["id"], turn["id"])
        try:
            with tempfile.TemporaryDirectory() as folder:
                schema = Path(folder) / "plan.json"
                schema.write_text(json.dumps(prompts.PLAN_SCHEMA), encoding="utf8")
                team = [a for a in self.store.data["agents"] if a["on"] and a["client"] not in self.signed_out]
                if not team:
                    raise KodverkError("Turn on at least one agent that is signed in first.")
                root = self.repo.root
                files = [self.files.path(f["id"]) for f in turn["files"]]
                runner.verify_login(client, root)
                reads = "read" if client in self.notion and manager.get("notion", True) else ""
                if manager.get("instead"):
                    self.log.add(log, "manager", {"kind": "note", "text": f"{runner.NAMES[client]} plans this, because {runner.NAMES[manager['instead']]} is out of limit"})
                prompt = prompts.manager(turn["text"], team, skills(root), earlier, files,
                                         [name for name in COMMON if not shutil.which(name)], bool(reads), self.notion,
                                         self.store.notes(), self.past(), self.limits_left(), {c: [m["id"] for m in found] for c, found in self.models.items()},
                                         [a["name"] for a in self.store.data["agents"] if not a["on"]])
                worker = workers.Worker(client, workers.command(client, manager["model"], writes=False, schema=schema, files=files, use_notion=reads),
                                        prompt, root)
                with self.lock:
                    self.planning = worker
                self.log.add(log, "manager", {"kind": "told", "text": prompt})
                for event in worker.events():
                    if event["kind"] == "said" and event["text"].startswith(("{", "```")):
                        continue  # The plan itself, which the page shows.
                    if event["kind"] == "error" and worker.parser.dropped:
                        continue  # It may still work out. A last failure is recorded below.
                    self.log.add(log, "manager", event)
                    self.touch()
                parser = worker.parser
                self.limits_seen(client, parser.limits)
                used = parser.tokens()
                turn["tokens"] = {kind: used[kind] + (turn.get("tokens") or {}).get(kind, 0) for kind in used}
                if worker.stopped:
                    raise KodverkError("Planning was stopped.")
                if parser.limited and not parser.finished:
                    self.refresh(client)
                    self.block(client)
                    other = self.other_manager(manager)
                    if not other:
                        raise KodverkError(f"{runner.NAMES[client]} ran out of limit while planning, and {runner.NAMES[OTHER[client]]} cannot plan now either. "
                                         "Try again after a reset.")
                    with self.lock:
                        turn.update(instead=client, planner=other["client"])
                    self.touch()
                    return self.make_plan(goal, turn, earlier, other)
                if parser.dropped and drops < len(QUICK):
                    self.log.add(log, "manager", {"kind": "note", "text": f"The connection was lost. Trying again in {QUICK[drops]} seconds"})
                    pause = Wait()
                    with self.lock:
                        self.planning, turn["retry"] = pause, True
                    self.touch()
                    if not pause.over(QUICK[drops]):
                        raise KodverkError("Planning was stopped.")
                    with self.lock:
                        turn["retry"] = False
                    return self.make_plan(goal, turn, earlier, manager, drops + 1)
                if parser.error and not parser.finished:
                    raise KodverkError(f"The manager could not plan this: {parser.error}")
                try:
                    answer = workers.answer(parser)
                except ValueError:
                    raise KodverkError("The manager did not return a usable plan. Plan it again.") from None
                reply, drafts, hires = self.read_plan(answer, team, self.sent_files(goal))
                remember = answer.get("remember") or []
        except (KodverkError, OSError) as problem:
            error = str(problem)
        self.log.add(log, "manager", {"kind": "error", "text": error} if error else {"kind": "said", "text": reply or f"Tasks in the plan: {len(drafts)}"})
        with self.lock:
            self.planning = None
            if drafts:
                for old in goal["turns"]:
                    if old["state"] == "planned":
                        old["state"] = "replaced"
            if isinstance(remember, list):
                self.store.suggest(remember[:10], {"goal": goal["id"], "turn": turn["id"]})
            turn.pop("retry", None)
            turn.update(state="failed" if error else "planned" if drafts else "answered", reply=reply, drafts=drafts, hires=hires, error=error)
            self.store.save()
        self.touch()
        self.spawn(self.refresh, client)

    def sent_files(self, goal):
        """Every file attached anywhere in this goal, by ID."""
        return {f["id"]: f for turn in goal["turns"] for f in turn.get("files", [])}

    def read_plan(self, answer, team, sent=()):
        """Trust nothing in the answer: rebuild every draft from checked values."""
        found = answer.get("tasks") if isinstance(answer, dict) else None
        reply = str(answer.get("reply") or "").strip()[:2000] if isinstance(answer, dict) else ""
        if not isinstance(found, list) or len(found) > 30 or not (found or reply):
            raise KodverkError("The manager did not find any tasks in this. Add more detail and send it again.")
        ids = {a["id"]: a["id"] for a in team}
        hires = self.read_hires(answer, team, ids)
        drafts = []
        for position, item in enumerate(found):
            title = tasks.clean(item.get("title"), "A task title")[:120]
            files = []
            for path in item.get("files") or []:
                path = str(path).strip().removeprefix("./")
                files += tasks.scopes(self.repo.root, [path]) if path else []
            drafts.append({
                "key": f"d{position + 1}", "title": title, "goal": str(item.get("goal") or title).strip(),
                "agent": ids.get(str(item.get("agent")), team[0]["id"]), "wants": item.get("client") if item.get("client") in OTHER else "",
                "why": str(item.get("why") or "")[:120], "files": files,
                "attachments": [x for x in dict.fromkeys(map(str, item.get("attachments") or [])) if x in sent],
                "after": [f"d{n + 1}" for n in item.get("after") or []
                          if isinstance(n, int) and 0 <= n < len(found) and n != position],
                "context": [str(x) for x in item.get("context") or [] if str(x).strip()],
                "acceptance": [str(x) for x in item.get("acceptance") or [] if str(x).strip()],
                "checks": [str(x).strip() for x in item.get("checks") or [] if str(x).strip()],
            })
        order(drafts)
        return reply, drafts, [h for h in hires if h["key"] in {d["agent"] for d in drafts}]

    def read_hires(self, answer, team, ids):
        """The agents the manager suggests. They exist only in this plan until the person starts it. Adds the names its tasks use for them to ids."""
        hires = []
        for item in (answer.get("agents") or [])[:3]:
            given, client = str(item.get("id") or ""), item.get("client")
            name = " ".join(str(item.get("name") or "").split())[:80]
            if not given or given in ids or not name or client not in OTHER:
                continue
            same = next((a for a in team if a["client"] == client and a["name"].casefold() == name.casefold()), None)
            if same:
                ids[given] = same["id"]
                continue
            instead = item.get("instead") if item.get("instead") in {a["id"] for a in team} else team[0]["id"]
            if client in self.signed_out:
                ids[given] = instead
                continue
            # No real agent's ID has a plus.
            ids[given] = f"+{len(hires) + 1}"
            hires.append({"key": ids[given], "name": name, "client": client, "job": str(item.get("job") or "").strip()[:600],
                          "model": item.get("model") if item.get("model") in [m["id"] for m in self.models[client]] else "",
                          "why": str(item.get("why") or "").strip()[:160], "instead": instead})
        return hires

    def past(self):
        """How each agent's earlier tasks in this project ended, in a few words."""
        found = {}
        for task in self.tasks().values():
            if task.get("app"):
                review = task.get("review") or {}
                counts = found.setdefault(task["agent_id"], dict.fromkeys(("merged", "discarded", "sent back by the person", "with problems found in review"), 0))
                counts["merged"] += task["status"] == "done"
                counts["discarded"] += task["status"] == "cancelled"
                counts["sent back by the person"] += any(e["kind"] == "you" for e in self.log.read(task["id"]))
                counts["with problems found in review"] += bool(must(review) or review.get("fixed"))
        return {agent: ", ".join(f"{n} {what}" for what, n in counts.items() if n) for agent, counts in found.items()}

    def limits_left(self):
        """One line for each client, with what is known about its limit."""
        lines = []
        for client in OTHER:
            if self.blocked(client):
                lines.append(f"{client}: out of limit now, so its tasks wait or go to a backup")
                continue
            windows = self.store.data["limits"].get(client, {})
            left = [f"{100 - (0 if w.get('resets') and w['resets'] <= time.time() else w['used']):.0f}% of the {WINDOW_NAMES[name]} limit left"
                    for name, w in windows.items() if name in WINDOW_NAMES]
            lines.append(f"{client}: {', '.join(left) or 'unknown'}")
        return lines

    def stop_planning(self):
        with self.lock:
            worker = self.planning
        if worker:
            worker.stop()

    def edit_draft(self, key, values):
        with self.lock:
            draft = next((d for d in self.planned()["drafts"] if d["key"] == key), None)
            if not draft:
                raise KodverkError("That task is no longer in the plan.")
            new = dict(draft)
            if "title" in values:
                new["title"] = tasks.clean(values["title"], "The task title")[:120]
                if draft["goal"] == draft["title"]:
                    new["goal"] = new["title"]
            if "goal" in values:
                new["goal"] = tasks.clean(values["goal"], "The task's result")
            if "files" in values:
                new["files"] = tasks.scopes(self.repo.root, values["files"])
            if "attachments" in values:
                sent = self.sent_files(self.store.goal())
                new["attachments"] = [x for x in tasks.strings(values["attachments"], "attachments") if x in sent]
            if "checks" in values:
                new["checks"] = tasks.strings(values["checks"], "checks")
            if "agent" in values:
                if not self.store.agent(values["agent"]) and values["agent"] not in [h["key"] for h in self.planned().get("hires", [])]:
                    raise KodverkError("That agent no longer exists.")
                if values["agent"] != draft["agent"]:
                    new.update(agent=values["agent"], why="You chose this agent")
            draft.update(new)
            self.store.save()
        self.touch()

    def hire(self, key):
        found = next((h for h in self.planned().get("hires", []) if h["key"] == key), None)
        if not found:
            raise KodverkError("That agent is no longer in the plan.")
        return found

    def edit_hire(self, key, values):
        """Change what a suggested agent runs on, before it exists."""
        with self.lock:
            hire = self.hire(key)
            client, model = values.get("client", hire["client"]), values.get("model", "")
            if client not in OTHER:
                raise KodverkError("An agent is made from Claude or Codex.")
            hire.update(client=client, model=model_name(model))
            self.store.save()
        self.touch()

    def drop_hire(self, key):
        """The person does not want this agent, so one they have gets its tasks."""
        with self.lock:
            hire, turn = self.hire(key), self.planned()
            on = [a for a in self.store.data["agents"] if a["on"]]
            to = next((a for a in on if a["id"] == hire["instead"]), on[0])
            for draft in turn["drafts"]:
                if draft["agent"] == key:
                    draft.update(agent=to["id"], why=f"Instead of a new {hire['name']}")
            turn["hires"].remove(hire)
            self.store.save()
        self.touch()

    def planned(self):
        """The plan in the open goal that has not started. There is at most one."""
        turn = next((t for t in self.store.goal()["turns"] if t["state"] == "planned"), None)
        if not turn:
            raise KodverkError("The plan can only be changed before it starts.")
        return turn

    def add_draft(self):
        with self.lock:
            goal = self.store.goal()
            agent = next((a for a in self.store.data["agents"] if a["on"]), None)
            if not agent:
                raise KodverkError("Turn on at least one agent first.")
            turn = next((t for t in goal["turns"] if t["state"] == "planned"), None)
            if not turn:
                if self.turns("planning"):
                    raise KodverkError("The manager is still planning. Wait for it, or stop it first.")
                turn = self.store.add_turn(goal, "", "planned")
            number = max([int(d["key"][1:]) for d in turn["drafts"]] or [0]) + 1
            turn["drafts"].append({"key": f"d{number}", "title": "New task", "goal": "New task", "agent": agent["id"],
                                   "why": "You added this task", "files": [], "attachments": [], "after": [], "context": [],
                                   "acceptance": [], "checks": []})
            self.store.save()
        self.touch()

    def remove_draft(self, key):
        with self.lock:
            turn = self.planned()
            turn["drafts"] = [d for d in turn["drafts"] if d["key"] != key]
            for draft in turn["drafts"]:
                draft["after"] = [k for k in draft["after"] if k != key]
            if not turn["drafts"]:
                turn["state"] = "dropped"
                if not turn["text"]:
                    self.store.goal()["turns"].remove(turn)
            self.store.save()
        self.touch()

    def start(self, checks, agents=()):
        """Pressing Start approves exactly the commands and the new agents that were on the screen."""
        with self.lock:
            turn = self.planned()
            if any(t["state"] == "planning" for t in self.store.goal()["turns"]):
                raise KodverkError("The manager is changing this plan. Wait for it, or stop it first.")
            drafts = order(turn["drafts"])
            shown = sorted({check for draft in drafts for check in draft["checks"]})
            hires = [h for h in turn.get("hires", []) if h["key"] in {d["agent"] for d in drafts}]
            if sorted(set(checks)) != shown or sorted(agents) != sorted(f"{h['key']} {h['client']} {h['model']}" for h in hires):
                raise KodverkError("The plan changed. Look at it again, then press Start.")
            base = git(self.repo.root, "branch", "--show-current")
            if not base:
                raise KodverkError("The project is not on a branch. Switch to one, for example with 'git switch main'.")
            try:
                git(self.repo.root, "rev-parse", "--verify", "HEAD")
            except KodverkError:
                raise KodverkError("This project has no commits yet. Commit your files first.") from None
            for hire in hires:
                added = self.store.add_agent(hire)
                for draft in drafts:
                    if draft["agent"] == hire["key"]:
                        draft["agent"] = added
            turn["hires"] = []
            ids = {}
            with self.repo.transaction() as registry:
                for draft in drafts:
                    agent = self.store.agent(draft["agent"])
                    task = tasks.create(registry, self.repo.root, {
                        "title": draft["title"], "goal": draft["goal"], "agent": agent["client"],
                        "scope": draft["files"], "context": draft["context"],
                        "acceptance": draft["acceptance"] or [draft["title"]], "verify": draft["checks"]})
                    task.update(app=True, agent_id=agent["id"], depends_on=[ids[k] for k in draft["after"]],
                                attachments=draft.get("attachments", []), approved=draft["checks"], queued=True, first=0, spans=[], results=[], asked="")
                    ids[draft["key"]] = task["id"]
            for draft in drafts:
                draft["task"] = ids[draft["key"]]
            turn["state"] = "started"
            self.store.data["banner"] = ""
            self.store.save()
        self.touch()

    def new_goal(self):
        """Earlier goals stay in the history, and their tasks carry on."""
        with self.lock:
            self.store.new_goal()
            self.store.save()
        self.touch()

    def open_goal(self, goal_id):
        with self.lock:
            if not self.store.goal(goal_id):
                raise KodverkError("That goal no longer exists.")
            self.store.data["open"] = goal_id
            self.store.save()
        self.touch()

    # Deciding what runs next

    def blocked(self, client):
        """When a client is out of limit, the details. A passed reset time clears it."""
        with self.lock:
            entry = self.store.data["blocked"].get(client)
            if entry and entry.get("until") and entry["until"] <= time.time():
                del self.store.data["blocked"][client]
                self.store.save()
                entry = None
            return entry

    def block(self, client):
        with self.lock:
            limits = self.store.data["limits"].get(client, {})
            full = [w for w in limits.values() if (w.get("used") or 0) >= 99.5 and w.get("resets")]
            until = max((w["resets"] for w in full), default=None)
            self.store.data["blocked"][client] = {"until": until, "since": time.time()}
            self.store.save()

    def usable(self, agent):
        return bool(agent) and agent["on"] and agent["client"] not in self.signed_out and not self.blocked(agent["client"])

    def waiting(self, task, registry):
        return [d for d in task.get("depends_on", []) if registry.get(d, {}).get("status") not in ("done", "cancelled")]

    def loop(self):
        while not self.closed:
            self.wake.wait(timeout=5)
            self.wake.clear()
            if not self.closed:
                try:
                    self.schedule()
                except (KodverkError, OSError, ValueError, KeyError) as problem:
                    self.banner(f"Kodverk could not start the next task: {problem}")

    def schedule(self):
        with self.lock:
            registry = self.tasks()
            ready = [t for t in registry.values() if t.get("app") and t.get("queued") and t["id"] not in self.runs
                     and t["status"] in ("assigned", "paused") and not self.waiting(t, registry)]
            for task_id in self.runs:
                registry[task_id]["status"] = "in_progress"  # It may still be starting.
            for task in sorted(ready, key=lambda t: (-t.get("first", 0), t["id"])):
                agent = self.store.agent(task["agent_id"])
                if agent and self.blocked(agent["client"]) and self.usable(self.store.agent(agent["backup"])):
                    self.hand_over(task["id"], agent["backup"], f"{runner.NAMES[agent['client']]} is out of limit")
                    agent = self.store.agent(agent["backup"])
                if not self.usable(agent) or agent["id"] in self.busy:
                    continue
                try:
                    tasks.check_conflicts(registry, task)
                except KodverkError:
                    continue  # Another unmerged task still holds these files.
                self.busy[agent["id"]] = task["id"]
                self.runs[task["id"]] = None
                task["status"] = "in_progress"  # Only in this copy, for the next comparison.
                self.spawn(self.work, task["id"], dict(agent))
                self.touch()

    # One task

    def work(self, task_id, agent):
        try:
            with self.repo.run_lock(task_id) as lock:
                self.run_task(task_id, agent, lock)
        except Stopped:
            self.halt(task_id, agent["id"], "stopped", "You stopped this agent. Its work is saved.")
        except (KodverkError, OSError, ValueError, subprocess.SubprocessError) as problem:
            self.halt(task_id, agent["id"], "failed", str(problem))
        finally:
            with self.lock:
                self.runs.pop(task_id, None)
                self.asks.pop(task_id, None)
                self.halting.discard(task_id)
                self.reviewing.pop(task_id, None)
                self.busy = {a: t for a, t in self.busy.items() if t != task_id}
            self.touch()
            self.refresh(agent["client"])

    def halt(self, task_id, agent_id, why, text, **extra):
        """Stop here and keep everything. The person decides what happens next."""
        with self.repo.transaction() as registry:
            task = registry[task_id]
            if task["status"] == "in_progress":
                try:
                    tasks.update(self.repo, registry, task, note("pause", summary=text or "Stopped"))
                except KodverkError:
                    task["status"] = "paused"
            task.update(queued=False, stop={"why": why, "text": text, **extra})
        self.record(task_id, agent_id, "note" if why == "stopped" else "error", text)

    def run_task(self, task_id, agent, lock):
        who, client = agent["id"], agent["client"]
        runner.verify_login(client, self.repo.root)
        task = self.act(task_id, note("start"), agent=client, queued=False, stop=None, first=0, review=None)
        asked = task.get("asked", "")
        self.bring_packages(task, who)
        if task["scope"]:
            prompts.shots(task).mkdir(mode=0o700, exist_ok=True)
        rounds = {"checks": 1, "review": 1}  # How often the agent may still fix each kind of problem.
        drops = row = 0  # Lost connections: all, and in a row without any work between them.
        while True:
            runner.verify_login(client, task["worktree"], self.repo.root)
            known = {skill["id"]: skill for skill in skills(self.repo.root)}
            files = [self.files.path(file_id) for file_id in task.get("attachments", [])]
            linked = "notion" in agent["perms"] and client in self.notion
            used = [known[s] for s in agent["skills"] if s in known]
            rules = hashlib.sha256(json.dumps([agent["job"], agent["perms"], used, linked]).encode()).hexdigest()[:16]
            resume = self.conversation(task, agent, rules)
            prompt = prompts.again(task, agent, asked, files) if resume else prompts.worker(
                task, agent, used, asked, files, linked, prompts.story(self.log.read(task_id)))
            args = workers.command(client, agent["model"], agent["perms"], bool(task["scope"]), task["verify"],
                                   git_dir=self.repo.state.parent, worktree=task["worktree"],
                                   effort=agent.get("effort", ""), trusted=[self.repo.root, task["worktree"]], files=files, use_notion="write" if linked else "", resume=resume,
                                   shots=prompts.shots(task) if task["scope"] else None)
            worker = workers.Worker(client, args, prompt, task["worktree"], lambda pid: record_client(lock, pid), files,
                                    bool(task["scope"]) and workers.EDIT in agent["perms"], resume)
            with self.lock:
                self.runs[task_id] = worker
                late = task_id in self.halting
            if late:
                worker.stop()
            began = saved = time.time()
            self.span(task_id, who, agent["name"], client, began, began, new=True)
            link = Path(task["worktree"], ".git")
            kept = link.read_bytes()
            self.record(task_id, who, "told", prompt)
            worked, lost = False, []
            for event in worker.events():
                worked = worked or event["kind"] in WORK
                if event["kind"] == "error" and (worker.parser.dropped or resume and not worked):
                    lost.append(event)  # Perhaps only the connection or the old conversation is gone.
                    continue
                if event["kind"] in ("asked", "withdrawn"):
                    self.asked(task_id, agent, worker, event)
                    continue
                self.record(task_id, who, event.pop("kind"), event.pop("text"), **event)
                if time.time() - saved > 2:
                    saved = time.time()
                    self.span(task_id, who, agent["name"], client, began, saved)
            record_client(lock, None)
            restore_link(link, kept, self.repo.state)
            self.span(task_id, who, agent["name"], client, began, time.time())
            parser = worker.parser
            self.limits_seen(client, parser.limits, who)
            self.count(task_id, "work", client, parser)
            row = 0 if worked else row
            again = parser.dropped and not worker.stopped and not self.closed and row < len(WAITS) and drops < DROPS
            if resume and not worked and not again and not (parser.dropped or parser.finished or parser.limited or worker.stopped or self.closed):
                self.change(task_id, session=None)
                self.record(task_id, who, "note", "Its earlier conversation could not be continued, so it gets the whole task again")
                task = self.task(task_id)
                continue
            for event in () if again else lost:
                self.record(task_id, who, event["kind"], event["text"])
            self.change(task_id, session={"client": client, "agent": who, "model": agent["model"], "rules": rules, "folder": task["worktree"],
                                          "id": parser.session, "size": parser.size, "at": time.time()} if parser.session else None)
            if self.closed or worker.stopped:
                return self.halt(task_id, who, "closed" if self.closed else "stopped",
                                 "Kodverk was closed while it worked." if self.closed else "You stopped this agent. Its work is saved.")
            if parser.limited and not parser.finished:
                return self.out_of_limit(task_id, agent)
            if again:
                self.wait_for_connection(task_id, who, WAITS[row], parser.error)
                if self.closed:
                    return self.halt(task_id, who, "closed", "Kodverk was closed while it worked.")
                drops, row, task = drops + 1, row + 1, self.task(task_id)
                continue
            if not parser.finished:
                return self.halt(task_id, who, "failed", parser.error or "The agent stopped before it finished.")
            with self.lock:
                self.runs[task_id] = None  # Finishing up.
            asked = self.submit(task_id, agent, parser.said, rounds)
            if not asked:
                return
            task = self.task(task_id)

    def wait_for_connection(self, task_id, who, seconds, why):
        """Nothing is wrong with the work, so the agent continues by itself a little later."""
        self.record(task_id, who, "note", f"The connection was lost, so it continues in {seconds} seconds. {why}")
        pause = Wait()
        with self.lock:
            self.runs[task_id], self.retrying[task_id] = pause, time.time() + seconds
            late = self.closed or task_id in self.halting
        if late:
            pause.stop()
        self.touch()
        passed = pause.over(seconds)
        with self.lock:
            self.runs[task_id] = None
            self.retrying.pop(task_id, None)
        self.touch()
        if not passed and not self.closed:
            raise Stopped

    def conversation(self, task, agent, rules):
        """The agent's own conversation about this task, when continuing it is possible and cheaper than starting over."""
        old = task.get("session") or {}
        same = {"client": agent["client"], "agent": agent["id"], "model": agent["model"], "rules": rules, "folder": task["worktree"]}
        if any(old.get(key) != value for key, value in same.items()):
            return ""
        if agent["client"] == "codex" and not (task["scope"] and workers.EDIT in agent["perms"]):
            return ""  # "codex exec" runs these, once.
        return old["id"] if old["size"] < SHORT or time.time() - old["at"] < CACHED else ""

    def count(self, task_id, kind, client, parser):
        """Keep how many tokens a run used, so a change to Kodverk can be measured."""
        used = parser.tokens()
        if used["new"] or used["cached"]:
            with self.repo.transaction() as registry:
                registry[task_id].setdefault("tokens", []).append({"kind": kind, "client": client, **used})

    def bring_packages(self, task, who):
        """Give the task's copy the packages installed in the project. Without them "npm test" cannot even start there."""
        for name in dependencies(self.repo.root):
            source, target = self.repo.root / name, Path(task["worktree"], name)
            if target.exists() or target.is_symlink() or not target.parent.is_dir() or not ignored(task["worktree"], name + "/"):
                continue
            # Next to the copy first, so an interrupted one is never taken for a complete one.
            half = Path(task["worktree"]).parent / f"packages-{time.time_ns()}"
            # Both make a copy that shares its space on disk until something changes, where the disk can.
            clone = ["cp", "-Rc"] if os.uname().sysname == "Darwin" else ["cp", "-R", "--reflink=auto"]
            process = subprocess.Popen([*clone, str(source), str(half)], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                       stderr=subprocess.DEVNULL, start_new_session=True)
            code, end = None, time.monotonic() + COPY_TIMEOUT
            while code is None and time.monotonic() < end and not self.closed and task["id"] not in self.halting:
                try:
                    code = process.wait(timeout=.2)
                except subprocess.TimeoutExpired:
                    pass
            workers.stop_group(process, patient=False)
            if code == 0:
                half.rename(target)
                continue
            shutil.rmtree(half, ignore_errors=True)
            if self.closed or task["id"] in self.halting:
                raise Stopped
            self.record(task["id"], who, "note", f"Could not copy {name} from the project, so checks that need it may not run")

    def asked(self, task_id, agent, worker, event):
        """An agent needs something its sandbox does not allow. It waits until the person answers."""
        if event.pop("kind") == "withdrawn":
            with self.lock:
                gone = self.asks.get(task_id, {}).pop(event["id"], None)
            if gone:
                self.record(task_id, agent["id"], "note", "The agent no longer needs an answer to this")
            return
        with self.lock:
            now = self.store.agent(agent["id"])
            always = event["browser"] and now and "browser" in now["perms"]
            grave = asking.grave(event["what"], event["text"])
            free = self.free and not grave
            if not always and not free:
                self.asks.setdefault(task_id, {})[event["id"]] = {**event, "agent": agent["id"], "worker": worker, "grave": grave}
        text = WANTS[event["what"]].format(event["text"]) + (f"\nWhy: {event['why']}" if event["why"] else "")
        if always:
            worker.answer(event["id"], True)
            self.record(task_id, agent["id"], "note", "Opened a browser to see its page, which you always allow")
            return
        if free:
            worker.answer(event["id"], True)
            self.record(task_id, agent["id"], "note", "Allowed, because you allow everything this session. " + text)
            return
        self.record(task_id, agent["id"], "note", "Asks you for permission. " + text)
        self.notify(f"{agent['name']} needs your permission: {event['why'] or event['text'][:120]}")

    def answer(self, task_id, ask_id, choice):
        """The person's answer: once, always (only for a browser that shows the agent's own page), session or no."""
        if choice not in ("once", "always", "session", "no"):
            raise KodverkError("Choose Allow once, Allow all this session, Always allow or Don't allow.")
        with self.lock:
            found = self.asks.get(task_id, {}).get(ask_id)
            if not found:
                raise KodverkError("The agent no longer waits for this answer.")
            if choice == "always":
                agent = self.store.agent(found["agent"])
                if not found["browser"] or not agent:
                    raise KodverkError("This can only be allowed once.")
                self.store.save_agent({"id": agent["id"], "perms": [*agent["perms"], "browser"]})
            if choice == "session":
                if found["grave"]:
                    raise KodverkError("This can only be allowed once.")
                return self.allow_all(True)
            del self.asks[task_id][ask_id]
        self.record(task_id, found["agent"], "note", {"once": "You allowed this once", "always": "You always allow this agent to open its pages in a browser",
                                                             "no": "You did not allow this"}[choice])
        found["worker"].answer(ask_id, choice != "no")

    def allow_all(self, on):
        """Answer yes to every agent of this project until Kodverk closes, except for what asking.grave names."""
        with self.lock:
            self.free = on
            waiting = [(task_id, ask_id) for task_id, found in self.asks.items() for ask_id, ask in found.items() if on and not ask["grave"]]
            found = [(task_id, self.asks[task_id].pop(ask_id)) for task_id, ask_id in waiting]
        for task_id, ask in found:
            self.record(task_id, ask["agent"], "note", "You allowed this and everything else this session")
            ask["worker"].answer(ask["id"], True)
        self.touch()

    def span(self, task_id, agent_id, name, client, start, end, new=False):
        """When each agent worked on a task. The timeline is drawn from this."""
        with self.repo.transaction() as registry:
            spans = registry[task_id].setdefault("spans", [])
            if new:
                spans.append({"agent": agent_id, "name": name, "client": client, "start": start, "end": end})
            else:
                spans[-1]["end"] = end

    def submit(self, task_id, agent, said, rounds):
        """Commit what the agent changed, run its checks and let the other plan review it. Returns what the agent must still fix, if anything."""
        who = agent["id"]
        task = self.task(task_id)
        tree = inspect_tree(task)
        extra = tasks.outside(task, tree)
        if extra:
            self.halt(task_id, who, "outside", "It changed files outside its task: " + ", ".join(extra), files=extra)
            return ""
        self.commit(task, agent)
        summary, remaining = workers.REMEMBER.sub("", said).partition("Remaining:")[0], workers.left(said)
        summary = summary.strip().rstrip("*#- \n") or "The agent gave no summary."
        tree = inspect_tree(task)
        results = self.run_checks(task, who)
        failed = [r for r in results if not r["ok"] and not r.get("missing")]  # No agent can fix a missing program.
        pictures = self.files.collect(prompts.shots(task), task.get("pictures", [])) if task["scope"] else []
        tried = task.get("tried") or {}  # What the work was when someone last asked for a change.
        same = tried.get("head") == tree["head"]
        now = {"head": tree["head"], "pictures": [p["mark"] for p in pictures], "asked": "engine"}
        # The same request to an agent that just changed nothing would only cost limit.
        if failed and rounds["checks"] and not same and not self.closed:
            rounds["checks"] -= 1
            self.act(task_id, note("checkpoint", summary=summary, tests=told(results)), results=results, pictures=pictures, tried={**now, "review": tried.get("review")})
            self.record(task_id, who, "note", "A check failed, so the agent is fixing it")
            return "These checks failed after you finished. Fix the cause. If a check looks for work you did not do, do that work now:\n" + "\n".join(
                f"$ {r['command']}\n{r['tail']}" for r in failed)
        # A failed check already needs the person. A review of unfinished work would only cost limit.
        old, repeats = tried.get("review"), task.get("repeats", 0)
        if failed or not tree["files"]:
            review = None
        elif same and tried["asked"] == "person" and tried["pictures"] == now["pictures"] and old and old["state"] != "skipped":
            review = old
            self.record(task_id, "reviewer", "note", f"The agent changed nothing, so {runner.NAMES[old['client']]} did not read the same work again")
        else:
            review = self.review(task, agent, tree, results, pictures, "\n".join(filter(None, [summary, remaining])))
            if review and review["state"] != "skipped":
                repeats = repeats + 1 if any(p.get("again") for p in must(review)) else 0
        if self.closed or task_id in self.halting:
            raise Stopped
        if review and must(review) and rounds["review"] and not same and repeats < REPEATS:
            rounds["review"] -= 1
            self.act(task_id, note("checkpoint", summary=summary, tests=told(results)), results=results, review=review, pictures=pictures,
                     repeats=repeats, tried={**now, "review": review})
            self.record(task_id, who, "note", "The review found problems, so the agent is fixing them")
            return ("Another agent reviewed your work and found these problems. Look at each one. Fix what is really wrong, and change nothing else. "
                    "If one is mistaken, or you cannot do it, leave it and say why in your summary. The reviewer and the person read your answer:\n" + prompts.bullets(problem_lines(must(review)), ""))
        self.act(task_id, note("finish", summary=summary, tests=told(results), remaining=remaining or "None reported"),
                 results=results, summary=summary, remaining=remaining, review=review, learned=workers.learned(said), asked="", queued=False,
                 nothing=not tree["files"], pictures=pictures, repeats=repeats, stuck="unchanged" if same else "again" if review and repeats >= REPEATS else "")
        self.record(task_id, who, "note", "Finished. Ready for you to review")
        return ""

    def review(self, task, agent, tree, results, pictures=(), answer="", drops=0):
        """A model of the other plan reads the change. It can only add information: when it fails, the task still reaches the person."""
        task_id, wanted = task["id"], self.store.data["reviewer"]
        if not wanted["on"]:
            return None
        client = OTHER[agent["client"]]
        name = runner.NAMES[client]
        earlier = task.get("review") or (task.get("tried") or {}).get("review") or {}  # From before the agent's last round.
        shown = [self.files.path(picture["id"]) for picture in pictures]

        def skipped(why):
            self.record(task_id, "reviewer", "note", f"Not reviewed by {name}. {why}")
            return {"client": client, "state": "skipped", "summary": why, "problems": earlier.get("problems", []), "fixed": 0}

        if client in self.signed_out:
            return skipped(f"{name} is not signed in.")
        if self.blocked(client):
            return skipped(f"{name} is out of limit.")
        self.record(task_id, "reviewer", "note", f"{name} is reading the changes")
        asked = [e["text"] for e in self.log.read(task_id) if e["kind"] == "you"]
        timer = None
        try:
            runner.verify_login(client, task["worktree"], self.repo.root)
            diff = git(task["worktree"], "-c", "core.quotepath=false", "diff", "--no-color", "--no-ext-diff", "--no-textconv", "--find-renames",
                       tree["base"], tree["head"], "--")
            with tempfile.TemporaryDirectory() as folder:
                schema = Path(folder) / "review.json"
                schema.write_text(json.dumps(prompts.REVIEW_SCHEMA), encoding="utf8")
                args = workers.command(client, wanted[client], writes=False, schema=schema, trusted=[self.repo.root, task["worktree"]], files=shown)
                worker = workers.Worker(client, args, prompts.reviewer(task, diff, told(results), asked, problem_lines(earlier.get("problems", [])), answer, shown), task["worktree"])
                with self.lock:
                    self.runs[task_id], self.reviewing[task_id] = worker, client
                    late = self.closed or task_id in self.halting
                if late:
                    worker.stop()
                timer = threading.Timer(REVIEW_TIMEOUT, worker.stop)
                timer.daemon = True
                timer.start()
                self.touch()
                for event in worker.events():
                    if event["kind"] in ("thinking", "read", "used"):
                        self.record(task_id, "reviewer", event.pop("kind"), event.pop("text"), **event)
            parser = worker.parser
            self.limits_seen(client, parser.limits)
            self.count(task_id, "review", client, parser)
            if parser.limited and not parser.finished:
                self.refresh(client)
                self.block(client)
                return skipped(f"{name} ran out of limit.")
            if self.closed or task_id in self.halting:
                return None
            if worker.stopped:
                return skipped("It took too long.")
            if parser.dropped and drops < len(QUICK):
                self.wait_for_connection(task_id, "reviewer", QUICK[drops], parser.error)
                return None if self.closed else self.review(task, agent, tree, results, pictures, answer, drops + 1)
            if not parser.finished:
                return skipped(f"It stopped early: {parser.error}")
            found = read_review(workers.answer(parser), bool(earlier.get("problems")))
        except (KodverkError, OSError, ValueError, subprocess.SubprocessError) as problem:
            return skipped(str(problem))
        finally:
            if timer:
                timer.cancel()
            with self.lock:
                self.reviewing.pop(task_id, None)
                if task_id in self.runs:
                    self.runs[task_id] = None
            self.touch()
        self.record(task_id, "reviewer", "said", f"{name}: {found['summary']}" + "".join("\n- " + line for line in problem_lines(found["problems"])))
        return {"client": client, "state": "problems" if must(found) else "ok", **found, "fixed": len(must(earlier))}

    def commit(self, task, agent):
        path = task["worktree"]
        if not git(path, "status", "--porcelain", "-z", "--untracked-files=normal"):
            return
        nested = [name for name in git(path, "ls-files", "--others", "--exclude-standard", "-z").split("\0") if name.endswith("/")]
        if nested:
            raise KodverkError("The agent created a separate Git project inside this one, so its work was not saved as a commit: "
                             + ", ".join(nested))
        message = f"{task['title']}\n\n{task['id']} by {agent['name']} ({runner.NAMES[agent['client']]}) with Kodverk"
        git(path, "add", "--all")
        try:
            git(path, "-c", "commit.gpgsign=false", "commit", "--quiet", "-m", message)
        except KodverkError as problem:
            raise KodverkError(f"Git could not save this work as a commit: {problem}") from None

    def run_checks(self, task, who):
        """Run only commands the person approved, in the task's own copy of the project."""
        self.checking.add(task["id"])
        try:
            return self.each_check(task, who)
        finally:
            self.checking.discard(task["id"])

    def each_check(self, task, who):
        results = []
        path = task["worktree"]

        def stopped():
            return self.closed or task["id"] in self.halting

        for check in task["verify"]:
            if check not in task.get("approved", []):
                raise KodverkError(f"This check was never approved, so it did not run: {check}")
            self.record(task["id"], who, "ran", check, by="relay")
            began = time.monotonic()
            with tempfile.TemporaryFile() as output:
                process = subprocess.Popen(["/bin/sh", "-c", check], cwd=path, env=runner.client_environment(),
                                           stdin=subprocess.DEVNULL, stdout=output, stderr=output, start_new_session=True)
                code = None
                while code is None and time.monotonic() - began < CHECK_TIMEOUT and not stopped():
                    try:
                        code = process.wait(timeout=.5)
                    except subprocess.TimeoutExpired:
                        pass
                workers.stop_group(process, patient=False)
                size = output.seek(0, os.SEEK_END)
                output.seek(max(0, size - 4000))
                tail = output.read().decode("utf8", "replace").strip()
            if code is None and stopped():
                raise Stopped
            if code is None:
                tail = (tail + "\nStopped because it ran for 15 minutes.").strip()
            result = {"command": check, "ok": code == 0, "code": code, "tail": tail, "seconds": round(time.monotonic() - began, 1)}
            results.append(result)
            missing = missing_program(code, tail, path)
            if missing:
                result["missing"] = missing
                self.record(task["id"], who, "result", f"Couldn't run this check. {missing} is not installed or not on the PATH", by="relay", blocked=True)
            else:
                self.record(task["id"], who, "result", ("Passed" if code == 0 else "Failed: " + (workers.outcome(tail) or f"exit code {code}")),
                            ok=code == 0, by="relay")
        # The work was committed first, so whatever is here now was made by the checks.
        if results and git(path, "status", "--porcelain", "-z", "--untracked-files=normal"):
            git(path, "reset", "--quiet", "--hard", "HEAD")
            git(path, "clean", "--quiet", "-fd")
        return results

    # Limits and handovers

    def out_of_limit(self, task_id, agent):
        client = agent["client"]
        self.refresh(client)
        self.block(client)
        name = runner.NAMES[client]
        title = self.task(task_id)["title"]
        backup = self.store.agent(agent["backup"])
        if self.usable(backup):
            self.hand_over(task_id, backup["id"], f"{name} ran out of limit")
            self.banner(f"{name} ran out of limit, so “{title}” moved to {backup['name']} with its files and a handover note.")
        else:
            self.halt(task_id, agent["id"], "limit", f"{name} ran out of limit. Its work is saved.")
            self.banner(f"{name} ran out of limit partway through “{title}”. Its work is saved. Change the agent to continue.")
        self.alert(f"{name} used all of its limit", always=True)

    def hand_over(self, task_id, new_id, why):
        new = self.store.agent(new_id)
        with self.repo.transaction() as registry:
            task = registry[task_id]
            old = self.store.agent(task["agent_id"])
            old_name = old["name"] if old else "another agent"
            if task["status"] == "in_progress":
                tasks.update(self.repo, registry, task, note("pause", summary=why))
            started = task["status"] != "assigned"
            if started and task["agent"] != new["client"]:
                tasks.update(self.repo, registry, task, note("transfer", agent=new["client"]))
                task["status"] = "paused"
            old_id = task["agent_id"]
            task.update(agent=new["client"], agent_id=new_id, queued=True, stop=None, first=1 if started else task.get("first", 0))
        if started:
            self.record(task_id, old_id, "handover", f"Handed the files and a note to {new['name']}. {why}")
            self.record(task_id, new_id, "handover", f"Got the files and a note from {old_name}")

    def banner(self, text):
        with self.lock:
            self.store.data["banner"] = text
            self.store.save()
        self.touch()

    def refresh(self, client):
        """Ask the client for its models and limits. This does not use the plan."""
        try:
            found = workers.account(client, self.repo.root)
        except (KodverkError, OSError, subprocess.SubprocessError):
            return
        if found["models"]:
            self.models[client] = found["models"]
        with self.lock:
            working = [a for a in self.busy if (self.store.agent(a) or {}).get("client") == client]
        self.limits_seen(client, found["limits"], *working)

    def limits_seen(self, client, limits, *working):
        texts = []
        with self.lock:
            if self.closed:
                return  # A slow answer must not write to, or alert about, a project that is no longer open.
            known = self.store.data["limits"].setdefault(client, {})
            alerts = self.store.data["alerts"]
            for window, new in limits.items():
                old = known.get(window) or {}
                used = new["used"]
                if used is None:
                    continue
                resets = new.get("resets")
                again = bool(old.get("resets") and resets and abs(resets - old["resets"]) > 600) or used < (old.get("used") or 0) - 1
                before = 0 if again else old.get("used", used)
                people = {} if again else dict(old.get("by", {}))
                for agent_id in working if used > before else ():
                    people[agent_id] = round(people.get(agent_id, 0) + (used - before) / len(working), 2)
                days = dict(old.get("days", {}))
                if window == WEEKLY and old and used > before:
                    today = time.strftime("%Y-%m-%d")
                    days[today] = round(days.get(today, 0) + used - before, 2)
                    days = dict(sorted(days.items())[-7:])
                known[window] = {"used": used, "resets": resets, "seen": time.time(), "by": people, "days": days}
                key = f"{client}:{window}"
                fired = 0 if again else alerts["fired"].get(key, 0)
                hit = max((level for level in alerts["levels"] if fired < level <= used), default=None)
                if hit:
                    fired = hit
                    # The first reading is where things stood already, not a crossing.
                    if old and (window != WEEKLY or alerts["weekly"]):
                        texts.append(f"{runner.NAMES[client]} reached {hit}% of its {WINDOW_NAMES[window]} limit")
                alerts["fired"][key] = fired
                entry = self.store.data["blocked"].get(client)
                if entry and used < 99 and not any((w.get("used") or 0) >= 99.5 for w in known.values()):
                    del self.store.data["blocked"][client]
            self.store.save()
            for text in texts:
                self.alert(text)
        self.touch()

    def alert(self, text, always=False):
        with self.lock:
            alerts = self.store.data["alerts"]
            alerts["recent"] = [{"id": time.time_ns(), "text": text, "at": tasks.now()}, *alerts["recent"]][:20]
            alerts["unread"] += 1
            self.store.save()
        self.notify(text)
        self.touch()

    def notify(self, text):
        """A Mac notification, for something the person should see while they do other work."""
        if self.store.data["alerts"]["mac"] and os.uname().sysname == "Darwin":
            script = ["on run argv", 'display notification (item 1 of argv) with title "Kodverk"', "end run"]
            args = [part for line in script for part in ("-e", line)]
            subprocess.Popen(["osascript", *args, text], stdin=subprocess.DEVNULL,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    # What the person can do to a task

    def stop(self, task_id):
        with self.lock:
            running, worker = task_id in self.runs, self.runs.get(task_id)
            if running:
                self.halting.add(task_id)
        if worker:
            worker.stop()
        if running:
            return
        self.change(task_id, queued=False)

    def stop_all(self):
        with self.lock:
            running = [w for w in self.runs.values() if w]
            self.halting.update(self.runs)
        with self.repo.transaction() as registry:
            for task in registry.values():
                if task.get("app") and task.get("queued"):
                    task.update(queued=False, stop={"why": "stopped", "text": "You stopped everything."})
        threads = [threading.Thread(target=worker.stop) for worker in running]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.touch()

    def resume(self, task_id):
        with self.lock:
            task = self.task(task_id)
            tasks.require(task, "assigned", "paused")
            stop = task.get("stop") or {}
            if stop.get("why") == "outside":
                raise KodverkError("First decide what to do with the files outside this task.")
            agent = self.store.agent(task["agent_id"])
            if not self.usable(agent):
                name = agent["name"] if agent else "That agent"
                raise KodverkError(f"{name} cannot work now. Change the agent to continue.")
            self.change(task_id, queued=True, stop=None, first=1)

    def resume_all(self):
        for task in self.tasks().values():
            if task.get("app") and task["status"] in ("assigned", "paused") and (task.get("stop") or {}).get("why") in ("stopped", "closed"):
                try:
                    self.resume(task["id"])
                except KodverkError:
                    continue

    def reassign(self, task_id, agent_id):
        agent = self.store.agent(agent_id)
        if not self.usable(agent):
            raise KodverkError("That agent cannot take work now.")
        with self.lock:
            task = self.task(task_id)
            if task["agent_id"] == agent_id:
                return
            running = task_id in self.runs
        if running:
            self.stop(task_id)
            for _ in range(200):
                if task_id not in self.runs:
                    break
                time.sleep(.1)
            else:
                raise KodverkError("The agent is still stopping. Try again in a moment.")
        task = self.task(task_id)
        tasks.require(task, "assigned", "paused")
        if (task.get("stop") or {}).get("why") == "outside":
            raise KodverkError("First decide what to do with the files outside this task.")
        self.hand_over(task_id, agent_id, "You changed the agent")
        self.touch()

    def outside(self, task_id, allow):
        """The person decides about edits the task was not meant to make."""
        task = self.task(task_id)
        stop = task.get("stop") or {}
        if stop.get("why") != "outside":
            raise KodverkError("There is nothing to decide for this task.")
        if allow:
            self.act(task_id, note("extend", scope=stop["files"]), stop=None, queued=True, first=1)
        else:
            files = ", ".join(stop["files"])
            self.change(task_id, stop=None, queued=True, first=1,
                        asked=f"You changed files outside your task: {files}. Undo those changes. Keep the rest.")
        self.touch()

    def send_back(self, task_id, text, files=()):
        text = tasks.clean(text, "Your note")
        files = self.files.chosen(list(files))
        if files:
            text += "\n\nAttached: " + ", ".join(f["name"] for f in files)
        with self.lock, self.merging:
            task = self.task(task_id)
            tasks.require(task, "review")
            agent = self.store.agent(task["agent_id"])
            if not self.usable(agent):
                raise KodverkError(f"{agent['name'] if agent else 'That agent'} cannot work now. Change the agent, then send it back.")
            # Reopening a review and queueing it are separate steps in tasks.py.
            self.act(task_id, note("start"))
            self.act(task_id, note("pause", summary="The person asked for a change"), asked=text, queued=True, first=2, stop=None,
                     attachments=[*task.get("attachments", []), *(f["id"] for f in files)],
                     tried={"head": task["handoffs"][-1]["git"]["head"], "pictures": [p["mark"] for p in task.get("pictures", [])],
                            "asked": "person", "review": task.get("review")})
        self.record(task_id, task["agent_id"], "you", text)

    def discard(self, task_id):
        """Drop a task without merging it. Its branch stays, so nothing is lost for good."""
        with self.lock, self.merging:
            task = self.task(task_id)
            if task_id in self.runs:
                raise KodverkError("An agent is working on this. Stop it first.")
            with self.repo.transaction() as registry:
                tasks.update(self.repo, registry, registry[task_id], note("cancel"))
                registry[task_id]["queued"] = False
                for other in registry.values():
                    if task_id in other.get("depends_on", []) and other["status"] == "assigned":
                        other.update(queued=False, stop={"why": "stopped", "text": f"It was waiting for “{task['title']}”, which you discarded."})
        self.clear_shots(task)
        self.touch()

    def clear_shots(self, task):
        """The agent's own pictures can go once a task is over. Kodverk kept copies."""
        if task.get("worktree"):
            shutil.rmtree(prompts.shots(task), ignore_errors=True)

    # Merging, always on this computer and never pushed

    def merge(self, task_id, despite_checks=False):
        if not self.merging.acquire(blocking=False):
            raise KodverkError("Another merge is running. Try again when it is done.")
        try:
            with self.repo.run_lock(task_id):
                return self.merge_task(task_id, despite_checks)
        finally:
            self.merging.release()
            self.touch()

    def merge_task(self, task_id, despite_checks):
        root = self.repo.root
        task = self.task(task_id)
        tasks.require(task, "review")
        base, path, who = task["base_branch"], task["worktree"], task["agent_id"]
        if any(not r["ok"] for r in task.get("results", [])) and not despite_checks:
            raise KodverkError("A check failed or could not run. Ask for changes, or choose to merge it anyway.")
        current = git(root, "branch", "--show-current")
        if current != base:
            raise KodverkError(f"Your project is on {current or 'no branch'}, but this work goes into {base}. Run 'git switch {base}' and try again.")
        gitdir = Path(git(root, "rev-parse", "--absolute-git-dir"))
        if any((gitdir / name).exists() for name in ("MERGE_HEAD", "rebase-merge", "rebase-apply", "CHERRY_PICK_HEAD")):
            raise KodverkError("Another merge or rebase is unfinished in your project. Finish it first.")
        self.unchanged(task)
        tip = git(root, "rev-parse", f"refs/heads/{base}")
        if git(path, "merge-base", "HEAD", tip) != tip and not task.get("nothing"):
            self.catch_up(task, tip, who)
            task = self.task(task_id)
            if any(not r["ok"] and not r.get("missing") for r in task["results"]):
                raise KodverkError(f"{base} changed since the review, and a check fails with the new version. Look at it again.")
        merged = None
        if not task.get("nothing"):
            try:
                git(root, "-c", "commit.gpgsign=false", "merge", "--no-ff", "--no-edit", "-m",
                    f"Merge {task_id}: {task['title']}", task["branch"])
            except KodverkError as problem:
                if (gitdir / "MERGE_HEAD").exists():
                    git(root, "merge", "--abort")
                reason = str(problem)
                if "overwritten" in reason or "would be" in reason:
                    reason = "You have uncommitted changes in files this task also changes. Commit or move them, then try again."
                raise KodverkError(f"Nothing was merged. {reason}") from None
            merged = git(root, "rev-parse", "HEAD")
        self.change(task_id, status="done", merged=merged, updated=tasks.now())
        self.store.suggest(task.get("learned", []), {"task": task_id})
        self.clear_shots(task)
        self.record(task_id, who, "note", f"You merged this into {base}" + (f" as {merged[:7]}" if merged else ""))
        return merged

    def unchanged(self, task):
        reviewed = task["handoffs"][-1]["git"]
        if inspect_tree(task, strict=True, reviewed=reviewed) != reviewed:
            raise KodverkError("The files changed after the agent finished. Ask for changes so the checks run again.")

    def catch_up(self, task, tip, who):
        """Bring the newer base branch into the task first, and check the result again."""
        path, base = task["worktree"], task["base_branch"]
        try:
            git(path, "-c", "commit.gpgsign=false", "merge", "--no-edit", "-m", f"Bring in {base}", tip)
        except KodverkError as problem:
            files = [f for f in git(path, "diff", "--name-only", "--diff-filter=U", "-z").split("\0") if f]
            if (Path(git(path, "rev-parse", "--absolute-git-dir")) / "MERGE_HEAD").exists():
                git(path, "merge", "--abort")
            if not files:
                raise KodverkError(f"Nothing was merged. {problem}") from None
            raise Conflict(base, files) from None
        self.record(task["id"], who, "note", f"{base} changed since the review, so the checks run again")
        results = self.run_checks(task, who)
        last = task["handoffs"][-1]
        self.act(task["id"], note("start"))
        self.act(task["id"], note("finish", summary=last["summary"], tests=told(results), remaining=last["remaining"]),
                 results=results, queued=False, stuck="")

    def fix_conflict(self, task_id):
        task = self.task(task_id)
        base = task["base_branch"]
        self.send_back(task_id, f"Your change and newer work in {base} touch the same lines. See what is new with "
                                f"'git diff HEAD...{base}' and change your files so both fit together. Do not run git merge.")

    def diff(self, task_id):
        """The changes a merge would add, as plain data for the page to draw."""
        task = self.task(task_id)
        reviewed = next((h["git"] for h in reversed(task["handoffs"]) if h["action"] == "finish"), None)
        path = Path(task.get("worktree", ""))
        if not reviewed:
            return []
        where = path if path.is_dir() else self.repo.root
        text = git(where, "-c", "core.quotepath=false", "diff", "--no-color", "--no-ext-diff", "--no-textconv",
                   "--find-renames", reviewed["base"], reviewed["head"], "--")
        return read_diff(text)

    def remove_agent(self, agent_id, off=False):
        with self.lock:
            agent = self.store.agent(agent_id)
            if not agent:
                raise KodverkError("That agent no longer exists.")
            if agent_id in self.busy:
                raise KodverkError(f"{agent['name']} is working. Stop it first.")
            others = [a for a in self.store.data["agents"] if a["id"] != agent_id and a["on"]]
            if not others:
                raise KodverkError("Keep at least one agent that can be given work.")
            to = next((a for a in others if a["id"] == agent["backup"]), others[0])
            for task in self.tasks().values():
                if task.get("app") and task.get("agent_id") == agent_id and task["status"] in ("assigned", "paused"):
                    queued, stop = task.get("queued"), task.get("stop")
                    self.hand_over(task["id"], to["id"], f"{agent['name']} was turned off")
                    self.change(task["id"], queued=queued, stop=stop)
            for draft in (d for turn in self.turns("planned") for d in turn["drafts"]):
                if draft["agent"] == agent_id:
                    draft.update(agent=to["id"], why=f"{agent['name']} was turned off")
            if off:
                agent["on"] = False
            else:
                self.store.data["agents"].remove(agent)
                for other in self.store.data["agents"]:
                    if other["backup"] == agent_id:
                        other["backup"] = ""
            self.store.save()
        self.touch()

    # Running

    def open(self):
        self.spawn(self.loop)
        self.spawn(self.watch_limits)

    def watch_limits(self):
        while not self.closed:
            for client in ("codex", "claude"):
                self.refresh(client)
            for _ in range(300):
                if self.closed:
                    return
                time.sleep(1)

    def close(self):
        """Stop the agents and keep their work. Called once, on the way out."""
        with self.lock:
            self.closed = True
        self.stop_planning()
        with self.lock:
            running = [w for w in self.runs.values() if w]
        for worker in running:
            worker.stop()
        deadline = time.monotonic() + 15
        while self.runs and time.monotonic() < deadline:
            time.sleep(.1)
        self.touch()


class Stopped(Exception):
    """The person stopped a task while Kodverk was preparing, checking or reviewing it."""


def read_review(answer, second=False):
    """Trust nothing in the answer. An unusable one counts as no review, never as a good one."""
    if not isinstance(answer, dict) or not isinstance(answer.get("problems"), list) or not str(answer.get("summary") or "").strip():
        raise KodverkError("Its answer could not be read.")
    problems = []
    for item in answer["problems"][:5]:
        if not isinstance(item, dict) or not str(item.get("problem") or "").strip():
            raise KodverkError("Its answer could not be read.")
        problems.append({key: str(item.get(key) or "").strip()[:600] for key in ("file", "problem", "fix")})
        problems[-1]["weight"] = "minor" if item.get("weight") == "minor" else "must"
        if second and item.get("again") is True:
            problems[-1]["again"] = True
    return {"summary": str(answer["summary"]).strip()[:1000], "problems": problems}


def must(review):
    """The problems that send work back. Reviews from before weights have only these."""
    return [p for p in review.get("problems", []) if p.get("weight") != "minor"]


def problem_lines(problems):
    return [" ".join(filter(None, [p.get("weight") == "minor" and "(minor)", p["file"] and p["file"] + ":", p["problem"], p["fix"]])) for p in problems]


def plan_log(goal_id, turn_id):
    return f"plan-{goal_id}-{turn_id}"


class Conflict(KodverkError):
    def __init__(self, base, files):
        self.files = files
        super().__init__(f"Nothing was merged. This work and newer changes in {base} touch the same lines in {', '.join(files)}.")


def restore_link(link, kept, state):
    """Undo any change to the file that ties a worktree to this repository.

    Git runs programs named in a repository's settings, so an agent must not be
    able to point Kodverk's own Git commands at settings it wrote.
    """
    if link.is_file() and not link.is_symlink() and link.read_bytes() == kept:
        return
    if link.is_symlink() or link.exists():
        link.rename(state / f"replaced-git-{time.time_ns()}")
    link.write_bytes(kept)


def told(results):
    return "; ".join(f"{r['command']}: " + ("passed" if r["ok"] else f"did not run, {r['missing']} is missing" if r.get("missing") else "failed")
                     for r in results) or "No checks were set"


def missing_program(code, output, folder):
    """The program a check needs and this computer lacks, so the check says nothing about the work."""
    if code != 127:
        return ""
    found = re.search(r"^\S*sh: (?:line )?(?:\d+: )?(.+?): (?:(?:command )?not found|No such file or directory)$", output, re.M)
    name = found.group(1) if found else ""
    # A file of the project itself is the agent's to fix.
    if "/" in name and (not name.startswith("/") or Path(name).is_relative_to(folder)):
        return ""
    return name[:80]


def read_diff(text, limit=3000):
    files, count = [], 0
    for line in text.split("\n"):
        if line.startswith("diff --git "):
            files.append({"file": line.split(" b/", 1)[-1], "adds": 0, "dels": 0, "rows": [], "note": ""})
            header = True
            continue
        if not files:
            continue
        file = files[-1]
        if header:
            if line.startswith("@@"):
                header = False
            else:
                if line.startswith("new file"):
                    file["note"] = "New file"
                elif line.startswith("deleted file"):
                    file["note"] = "Deleted"
                elif line.startswith("rename from "):
                    file["note"] = "Renamed from " + line[12:]
                elif line.startswith("Binary files"):
                    file["note"] = "Not a text file"
                continue
        if line.startswith("@@"):
            match = re.match(r"@@ -(\d+)\S* \+(\d+)\S* @@ ?(.*)", line)
            old, new = int(match.group(1)), int(match.group(2))
            file["rows"].append(["@", old, new, match.group(3)])
            continue
        sign = line[:1]
        if sign not in "+- " or not sign:
            continue
        file["adds"] += sign == "+"
        file["dels"] += sign == "-"
        count += 1
        if count <= limit:
            file["rows"].append([sign, old if sign != "+" else None, new if sign != "-" else None, line[1:2000]])
        else:
            file["cut"] = True
        old += sign != "+"
        new += sign != "-"
    return files
