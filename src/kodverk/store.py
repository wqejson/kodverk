"""What the app remembers besides tasks: agents, skills, the plan, alerts and logs."""

import copy
import json
import os
import re
import shutil
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import quote, unquote, urlparse

from .repository import KodverkError
from .tasks import clean, now

PERMS = ("edit", "checks", "network", "browser", "notion")  # "Always allow" turns on "browser".
CLIENTS = ("claude", "codex")
NOTE, PAGE, IDEAS = 300, 3000, 12  # Characters in one note and in the whole memory. The manager reads all of it for every goal.
REFUSED = 50  # Suggestions the person said no to, so nobody offers them again.
DEFAULTS = {
    "version": 1,
    "agents": [
        {"id": "scripts", "name": "Scripts agent", "client": "codex", "model": "", "effort": "", "on": True, "backup": "infra",
         "job": "Writes and fixes scripts, tests and CI workflows.", "skills": [], "perms": ["edit", "checks"]},
        {"id": "infra", "name": "Infra agent", "client": "claude", "model": "", "effort": "", "on": True, "backup": "scripts",
         "job": "Owns Docker, Terraform and anything that touches servers. Never changes app code.",
         "skills": [], "perms": ["edit", "checks"]},
        {"id": "docs", "name": "Docs agent", "client": "claude", "model": "", "effort": "", "on": True, "backup": "scripts",
         "job": "Writes runbooks and keeps the docs in step with the code.", "skills": [], "perms": ["edit"]},
    ],
    "manager": {"client": "claude", "model": "", "notion": True},
    "reviewer": {"on": True, "claude": "", "codex": ""},  # The model each plan reads the other plan's work with.
    "goals": [],  # Each is a conversation: the person's messages and the plan each one led to.
    "open": "",
    "memory": {"notes": [], "ideas": [], "last": 0},  # Ideas are suggestions the person has not answered.
    "alerts": {"levels": [50, 70, 75, 90], "shown": [50, 70, 75, 90, 95], "app": True, "mac": True,
               "weekly": True, "recent": [], "unread": 0, "fired": {}},
    "limits": {},
    "blocked": {},
    "banner": "",
}


def write_private(path, text):
    temporary = path.with_name(path.name + ".new")
    with os.fdopen(os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf8") as file:
        file.write(text)
    os.replace(temporary, path)


class Store:
    """One JSON file, changed only by the single running app."""

    def __init__(self, repo):
        self.repo = repo
        self.path = repo.state / "app.json"
        self.lock = threading.RLock()
        self.data = copy.deepcopy(DEFAULTS)
        if self.path.exists():
            try:
                saved = json.loads(self.path.read_text(encoding="utf8"))
                if saved["version"] != 1:
                    raise ValueError
            except (ValueError, KeyError, TypeError):
                raise KodverkError(f"Cannot read {self.path}. Move it aside to start with default agents.") from None
            self.data.update(saved)
        old = self.data.pop("goal", None)
        if old and not self.data["goals"]:
            self.keep_old_goal(old)
        if not self.goal():
            self.new_goal()

    def save(self):
        with self.lock:
            write_private(self.path, json.dumps(self.data, indent=1) + "\n")

    # Goals

    def goal(self, goal_id=None):
        """One goal, or the one that is open on the page."""
        wanted = goal_id or self.data["open"]
        return next((g for g in self.data["goals"] if g["id"] == wanted), None)

    def new_goal(self):
        goal = next((g for g in self.data["goals"] if not g["turns"]), None)
        if not goal:
            number = max([int(g["id"][1:]) for g in self.data["goals"]] or [0]) + 1
            goal = {"id": f"g{number}", "turns": []}
            self.data["goals"].append(goal)
        self.data["open"] = goal["id"]
        return goal

    def add_turn(self, goal, text, state):
        """One message from the person, with the manager's answer and plan once they exist."""
        number = max([int(t["id"][1:]) for t in goal["turns"]] or [0]) + 1
        turn = {"id": f"m{number}", "text": text, "at": now(), "state": state, "reply": "", "drafts": [], "error": ""}
        goal["turns"].append(turn)
        return turn

    def keep_old_goal(self, old):
        """Earlier versions kept only the latest goal, with one plan."""
        if not old.get("text") and not old.get("drafts"):
            return
        state = old["state"] if old["state"] in ("planned", "started") else "failed"
        turn = self.add_turn(self.new_goal(), old.get("text", ""), state)
        turn.update(drafts=old.get("drafts", []), error=old.get("error", "") or ("" if state != "failed" else "This was not planned."))
        for draft, task_id in zip(order(turn["drafts"]), old.get("tasks", [])):
            draft["task"] = task_id

    # Memory: short notes about the project that outlive a goal

    def notes(self):
        with self.lock:
            return [n["text"] for n in self.data["memory"]["notes"]]

    def suggest(self, texts, source):
        """Offer notes to the person. Nothing is remembered until they keep it, and nothing they know or refused is offered again."""
        with self.lock:
            memory = self.data["memory"]
            for text in texts:
                text = " ".join(str(text).split())[:NOTE]
                known = [x["text"] for x in memory["notes"] + memory["ideas"]] + memory.get("refused", [])
                if text and not any(alike(text, old) for old in known):
                    memory["last"] += 1
                    memory["ideas"].append({"id": f"n{memory['last']}", "text": text, **source})
            memory["ideas"] = memory["ideas"][-IDEAS:]
            self.save()

    def save_note(self, text, note_id=None):
        """Add a note, change one, or keep a suggestion."""
        text = " ".join(clean(text, "The note").split())
        if len(text) > NOTE:
            raise KodverkError(f"Keep a note under {NOTE} characters. Split it, or leave out what is not needed every time.")
        with self.lock:
            memory = self.data["memory"]
            old = next((n for n in memory["notes"] if n["id"] == note_id), None)
            idea = next((n for n in memory["ideas"] if n["id"] == note_id), None)
            if note_id and not old and not idea:
                raise KodverkError("That note is gone.")
            if sum(len(n["text"]) for n in memory["notes"] if n is not old) + len(text) > PAGE:
                raise KodverkError("The memory is full. Delete or shorten a note first, so planning stays cheap.")
            if old:
                old["text"] = text
            else:
                memory["ideas"] = [n for n in memory["ideas"] if n is not idea]
                memory["last"] += not idea
                memory["notes"].append({"id": idea["id"] if idea else f"n{memory['last']}", "text": text})
            self.save()

    def remove_note(self, note_id):
        with self.lock:
            memory = self.data["memory"]
            memory["refused"] = (memory.get("refused", []) + [n["text"] for n in memory["ideas"] if n["id"] == note_id])[-REFUSED:]
            for kind in ("notes", "ideas"):
                memory[kind] = [n for n in memory[kind] if n["id"] != note_id]
            self.save()

    # Agents

    def agent(self, agent_id):
        return next((a for a in self.data["agents"] if a["id"] == agent_id), None)

    def add_agent(self, hire):
        """Turn an agent the manager suggested into a real one. One on the other plan takes over when its limit runs out."""
        with self.lock:
            backup = next((a["id"] for a in self.data["agents"] if a["on"] and a["client"] != hire["client"]), "")
            return self.save_agent({**{k: hire[k] for k in ("name", "client", "model", "job")}, "backup": backup})

    def save_agent(self, given):
        """Create or change an agent. Everything is checked because it reaches a command line."""
        with self.lock:
            old = self.agent(given.get("id"))
            agent = dict(old or {"job": "", "skills": [], "perms": ["edit", "checks"], "backup": "", "on": True,
                                 "client": "claude", "model": "", "effort": "", "name": "New agent"})
            agent.setdefault("effort", "")
            agent.update({k: v for k, v in given.items() if k in agent and k != "id"})
            agent["name"] = clean(agent["name"], "The agent's name")[:80]
            if agent["client"] not in CLIENTS:
                raise KodverkError("An agent is made from Claude or Codex.")
            if not isinstance(agent["job"], str) or not isinstance(agent["on"], bool):
                raise KodverkError("Those agent settings are not valid.")
            if old and agent["client"] != old["client"] and "model" not in given:
                agent["model"] = ""
            agent["model"] = model_name(agent["model"])
            if agent["effort"] not in ("", "low", "medium", "high"):
                raise KodverkError("Thinking is low, medium or high.")
            known = {skill["id"] for skill in skills(self.repo.root)}
            agent["skills"] = [s for s in agent["skills"] if s in known]
            agent["perms"] = [p for p in PERMS if p in agent["perms"]]
            others = {a["id"] for a in self.data["agents"]} - {given.get("id")}
            if agent["backup"] not in others:
                agent["backup"] = ""
            if old:
                old.update(agent)
            else:
                taken = {a["id"] for a in self.data["agents"]}
                base = slug(agent["name"]) or "agent"
                agent["id"] = next(i for i in [base, *(f"{base}-{n}" for n in range(2, 999))] if i not in taken)
                self.data["agents"].append(agent)
            self.save()
            return agent["id"]


def order(drafts):
    """Prerequisites first. Refuse a circle."""
    done, left = [], list(drafts)
    while left:
        ready = [d for d in left if not set(d["after"]) & {x["key"] for x in left}]
        if not ready:
            raise KodverkError("Some tasks wait for each other in a circle. Remove one of them or plan it again.")
        done += ready
        left = [d for d in left if d not in ready]
    return done


def model_name(value):
    # Model names end up as an argument, so nothing that looks like an option.
    if not isinstance(value, str) or (value and not re.fullmatch(r"[A-Za-z0-9][\w.\[\]:/-]{0,99}", value)):
        raise KodverkError("That model name is not valid.")
    return value


def slug(name):
    return "-".join(re.findall(r"[a-z0-9]+", name.lower()))[:60]


# Skills: plain SKILL.md files in the project, so both clients and Git can see them.

def skill_folder(root):
    return Path(root) / ".agents" / "skills"


def split_skill(text):
    match = re.match(r"\A---\r?\n(.*?)\r?\n---\r?\n?(.*)\Z", text, re.S)
    return (match.group(1).splitlines(), match.group(2)) if match else ([], text)


def fields(lines):
    found = {}
    key = None
    for line in lines:
        match = re.match(r"([A-Za-z_-]+):\s*(.*)$", line)
        if match:
            key = match.group(1)
            value = match.group(2).strip()
            if value[:1] == '"' and value[-1:] == '"' and len(value) > 1:
                try:
                    value = json.loads(value)
                except ValueError:
                    value = value[1:-1]
            elif value[:1] == "'" and value[-1:] == "'" and len(value) > 1:
                value = value[1:-1].replace("''", "'")
            found[key] = "" if value in (">", "|", ">-", "|-") else value
        elif key and line.startswith((" ", "\t")):
            found[key] = (found[key] + " " + line.strip()).strip()
    return found


def alike(one, two):
    """Do two notes say nearly the same? Agents that hit the same thing word it differently, but name the same file or setting."""
    one, two = ({w.strip(".,:;!?\"'()`").casefold() for w in text.split()} - {""} for text in (one, two))
    both = one & two
    if len(both) >= 0.8 * max(len(one), len(two)):
        return True
    named = any(re.search(r"\w[/_]\w", w) for w in both)
    small = {w for w in both if len(w) < 4 and not w.isdigit()}
    return named and len(both - small) >= 4


def skills(root):
    found = []
    folder = skill_folder(root)
    for path in sorted(folder.glob("*/SKILL.md")) if folder.is_dir() else []:
        if path.is_symlink() or path.parent.is_symlink():
            continue
        try:
            lines, body = split_skill(path.read_text(encoding="utf8")[:200_000])
        except (OSError, UnicodeDecodeError):
            continue
        meta = fields(lines)
        words = path.parent.name.replace("-", " ").replace("_", " ")
        found.append({"id": path.parent.name, "name": meta.get("title") or words[:1].upper() + words[1:],
                      "when": meta.get("description", ""), "body": body.strip("\n"),
                      "source": meta.get("source", ""), "path": str(path.relative_to(root))})
    return found


def save_skill(root, given):
    name = clean(given.get("name"), "The skill's name")[:80]
    when, body = given.get("when", ""), given.get("body", "")
    if not isinstance(when, str) or not isinstance(body, str) or len(body) > 200_000:
        raise KodverkError("Those skill settings are not valid.")
    folder = skill_folder(root)
    existing = {skill["id"]: skill for skill in skills(root)}
    skill_id = given.get("id")
    if "body" not in given and skill_id in existing:
        body = existing[skill_id]["body"]
    if skill_id is not None and skill_id not in existing:
        raise KodverkError("That skill no longer exists.")
    if skill_id is None:
        base = slug(name) or "skill"
        skill_id = next(i for i in [base, *(f"{base}-{n}" for n in range(2, 999))] if not (folder / i).exists())
    path = folder / skill_id / "SKILL.md"
    for parent in (folder.parent, folder, path.parent):
        if parent.is_symlink():
            raise KodverkError(f"{parent} is a link. Skills must be real folders in this project.")
    # Keep settings this app does not know about.
    old = split_skill(path.read_text(encoding="utf8"))[0] if path.exists() else []
    keep, skipping = [], False
    for line in old:
        if re.match(r"[A-Za-z_-]+:", line):
            skipping = line.split(":")[0] in ("name", "title", "description", "source")
        if not skipping:
            keep.append(line)
    source = given.get("source") or existing.get(skill_id, {}).get("source", "")
    head = [f"name: {skill_id}", f"title: {json.dumps(name, ensure_ascii=False)}",
            f"description: {json.dumps(' '.join(when.split()), ensure_ascii=False)}"]
    if source:
        head.append(f"source: {json.dumps(source)}")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(["---", *head, *keep, "---", "", body.strip("\n"), ""]), encoding="utf8")
    return skill_id


def remove_skill(repo, skill_id):
    if skill_id not in {skill["id"] for skill in skills(repo.root)}:
        raise KodverkError("That skill no longer exists.")
    trash = repo.state / "deleted-skills"
    trash.mkdir(mode=0o700, exist_ok=True)
    shutil.move(str(skill_folder(repo.root) / skill_id), str(trash / f"{skill_id}-{int(time.time())}"))


def import_skill(root, link):
    """Copy one SKILL.md from a public GitHub repository. Nothing is run."""
    link = link.strip() if isinstance(link, str) else ""
    url = urlparse(link)
    parts = [unquote(part) for part in url.path.split("/") if part]
    if url.scheme != "https" or url.netloc.lower() not in ("github.com", "www.github.com") or len(parts) < 2 or ".." in parts:
        raise KodverkError("Use a link that starts with https://github.com/owner/project.")
    owner, project = parts[0], parts[1].removesuffix(".git")
    reference, folder = "HEAD", []
    if len(parts) > 3 and parts[2] in ("tree", "blob"):
        reference, folder = parts[3], parts[4:]
    if folder and folder[-1].lower() == "skill.md":
        folder = folder[:-1]
    address = "https://raw.githubusercontent.com/" + "/".join(quote(p, safe="") for p in [owner, project, reference, *folder, "SKILL.md"])
    try:
        with urllib.request.urlopen(address, timeout=15) as response:
            raw = response.read(200_001)
    except urllib.error.HTTPError as error:
        if error.code == 404:
            raise KodverkError("There is no SKILL.md in that folder. Open the skill's own folder on GitHub and copy that link.") from None
        raise KodverkError(f"GitHub answered with error {error.code}. Try again later.") from None
    except OSError:
        raise KodverkError("Could not reach GitHub. Check your connection and try again.") from None
    try:
        text = raw.decode("utf8")
    except UnicodeDecodeError:
        raise KodverkError("That file is not text.") from None
    if len(raw) > 200_000:
        raise KodverkError("That skill is too large to import.")
    lines, body = split_skill(text)
    meta = fields(lines)
    words = (meta.get("title") or meta.get("name") or (folder[-1] if folder else project)).replace("-", " ").replace("_", " ")
    return save_skill(root, {"name": words[:1].upper() + words[1:], "when": meta.get("description", ""), "body": body,
                             "source": f"github.com/{owner}/{project}"})


class Log:
    """Append-only event files, one per task, readable only by the person."""

    def __init__(self, repo):
        self.folder = repo.state / "events"
        self.folder.mkdir(mode=0o700, exist_ok=True)
        self.lock = threading.Lock()
        self.cache = {}

    def path(self, name):
        return self.folder / f"{name}.jsonl"

    def read(self, name):
        with self.lock:
            return list(self._load(name))

    def _load(self, name):
        if name not in self.cache:
            events = []
            if self.path(name).exists():
                for line in self.path(name).read_text(encoding="utf8").splitlines():
                    try:
                        events.append(json.loads(line))
                    except ValueError:
                        pass  # The last line can be cut short by a crash.
            self.cache[name] = events
        return self.cache[name]

    def add(self, name, agent, event):
        entry = {"at": now(), "agent": agent, **event}
        with self.lock:
            self._load(name).append(entry)
            with os.fdopen(os.open(self.path(name), os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600), "a", encoding="utf8") as file:
                file.write(json.dumps(entry, ensure_ascii=False) + "\n")
        return entry
