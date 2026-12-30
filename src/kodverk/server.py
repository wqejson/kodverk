"""The local page. It can start programs, so every request is checked first."""

import hashlib
import hmac
import json
import mimetypes
import secrets
import threading
import time
import webbrowser
from http.cookies import CookieError, SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, urlparse

from . import store
from .engine import Conflict, plan_log
from .files import IMAGES, LARGEST
from .home import App, first_version_needed
from .repository import KodverkError, git
from .runner import NAMES, widen_path

WEB = Path(__file__).parent / "web"
PORT = 4778
POLICY = ("default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; font-src 'self'; "
          "img-src 'self' data:; connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'")


def status_of(task, registry, engine):
    """One word for the page, derived from the task's real state."""
    state = task["status"]
    if state in ("review", "done", "cancelled"):
        return {"done": "merged"}.get(state, state)
    if state == "in_progress" or task["id"] in engine.runs:
        return "working"
    if task.get("queued"):
        return "waiting" if engine.waiting(task, registry) else "queued"
    return (task.get("stop") or {}).get("why") or "stopped"


def snapshot(app):
    """Everything the page shows, except full logs and diffs."""
    with app.lock:  # Never one project's tasks beside another project's folder.
        shown = project(app.engine) if app.engine else {"project": None, "now": time.time()}
        return {**shown, "setup": app.describe()}


def project(engine):
    with engine.lock:
        data = json.loads(json.dumps(engine.store.data))
        checking, reviewing, retrying = set(engine.checking), dict(engine.reviewing), dict(engine.retrying)
        free = engine.free
        blocked = {c: engine.blocked(c) for c in NAMES}
        asks = {t: [{k: a[k] for k in ("id", "agent", "what", "text", "why", "browser", "grave")} for a in found.values()]
                for t, found in engine.asks.items()}
    registry = engine.tasks()
    goal = next(g for g in data["goals"] if g["id"] == data["open"])
    mine = {d.get("task") for t in goal["turns"] for d in t["drafts"]}
    for turn in goal["turns"]:
        steps = engine.log.read(plan_log(goal["id"], turn["id"]))
        turn.update(steps=len(steps), recent=glimpse(steps, 1) if turn["state"] == "planning" else [])
    shown = []
    for task in registry.values():
        if not task.get("app") or task["status"] == "cancelled":
            continue
        if task["id"] not in mine and task["status"] == "done":
            continue
        events = engine.log.read(task["id"])
        holder = None
        if task.get("queued") and not engine.waiting(task, registry):
            holder = next((o["id"] for o in registry.values() if o["id"] != task["id"] and conflicts(task, o)), None)
        shown.append({
            "id": task["id"], "title": task["title"], "goal": task["goal"], "agent": task["agent_id"],
            "state": status_of(task, registry, engine), "files": task["scope"], "after": task.get("depends_on", []),
            "waits": engine.waiting(task, registry), "holder": holder, "stop": task.get("stop"),
            "checking": task["id"] in checking, "checks": task["verify"], "results": task.get("results", []),
            "tokens": spent(task), "reviewing": reviewing.get(task["id"]), "retry": retrying.get(task["id"]), "review": task.get("review"),
            "summary": task.get("summary", ""), "remaining": task.get("remaining", ""), "asked": task.get("asked", ""),
            "spans": task.get("spans", []), "base": task.get("base_branch") or "", "merged": task.get("merged"),
            "nothing": task.get("nothing", False), "stuck": task.get("stuck", ""),
            "pictures": [{k: v for k, v in p.items() if k != "mark"} for p in task.get("pictures", [])], "steps": len(events), "recent": glimpse(events, 6),
            "first": task.get("first", 0), "asks": asks.get(task["id"], []),
        })
    data["alerts"].pop("fired")
    return {
        "project": engine.repo.root.name, "folder": str(engine.repo.root),
        "branch": engine.branch(), "now": time.time(),
        "goal": {"title": title_of(goal), **goal}, "goals": goals(data["goals"], registry), "tasks": shown, "agents": data["agents"],
        "busy": dict(engine.busy), "free": free, "manager": data["manager"], "reviewer": data["reviewer"], "models": engine.models, "limits": data["limits"],
        "blocked": blocked, "signed_out": sorted(engine.signed_out), "alerts": data["alerts"], "banner": data["banner"],
        "memory": {"notes": data["memory"]["notes"], "ideas": data["memory"]["ideas"], "page": store.PAGE}, "skills": [brief(s) for s in store.skills(engine.repo.root)],
    }


def brief(skill):
    """A skill without its text, which can be long. The page asks for it when someone opens the skill, and again when the mark changes."""
    return {**{k: v for k, v in skill.items() if k != "body"}, "mark": hashlib.sha256(skill["body"].encode()).hexdigest()[:12]}


def skill_text(engine, skill_id):
    found = next((s for s in store.skills(engine.repo.root) if s["id"] == skill_id), None)
    if not found:
        raise KodverkError("That skill no longer exists.")
    return {"body": found["body"]}


def later(entries, after):
    """Only the steps the page does not have yet. A log never changes, it only grows."""
    start = int(after) if after.isdecimal() and int(after) <= len(entries) else 0
    return {"from": start, "steps": entries[start:]}


def spent(task):
    """Tokens of all runs of a task, apart for the work and its reviews."""
    return {kind: {name: sum(run[name] for run in task.get("tokens", []) if run["kind"] == kind) for name in ("new", "cached")} for kind in ("work", "review")}


def glimpse(events, count):
    """The latest steps without their long parts, which only the full log needs."""
    return [{**{k: v for k, v in e.items() if k != "output"}, "text": e["text"][:400]}
            for e in [e for e in events[-count - 1:] if e["kind"] != "told"][-count:]]


def title_of(goal):
    first = next((t for t in goal["turns"]), None)
    if not first:
        return ""
    return (first["text"].strip().split("\n")[0] or first["drafts"][0]["title"])[:120]


def goals(all_goals, registry):
    """The history: every goal someone wrote in, latest first."""
    found = []
    for goal in all_goals:
        if not goal["turns"]:
            continue
        states = {t["state"] for t in goal["turns"]}
        work = [registry[d["task"]] for t in goal["turns"] for d in t["drafts"] if d.get("task") in registry]
        status = {t["status"] for t in work}
        found.append({"id": goal["id"], "title": title_of(goal), "at": goal["turns"][-1]["at"], "state":
                      "planning" if "planning" in states else "review" if "review" in status
                      else "working" if "in_progress" in status or any(t.get("queued") for t in work)
                      else "stopped" if status & {"paused", "assigned"} else "planned" if "planned" in states
                      else "merged" if "done" in status else ""})
    return sorted(found, key=lambda g: (g["at"], int(g["id"][1:])), reverse=True)


def conflicts(task, other):
    from .tasks import check_conflicts
    try:
        check_conflicts({other["id"]: other}, task)
    except KodverkError:
        return True
    return False


def agent_log(engine, agent_id):
    """Everything one agent did, grouped by task, in the order it happened."""
    entries = []
    for task in engine.tasks().values():
        if task.get("app"):
            entries += [{**{k: v for k, v in e.items() if k != "output"}, "task": task["id"], "title": task["title"]} for e in engine.log.read(task["id"])
                        if e["agent"] == agent_id]
    return sorted(entries, key=lambda e: e["at"])[-3000:]


def task_log(engine, task_id):
    """The whole conversation about one task, whoever worked on it."""
    task = engine.task(task_id)
    return [{**e, "task": task_id, "title": task["title"]} for e in engine.log.read(task_id)]


def planning_log(engine, turn_id):
    goal = engine.store.goal()
    if turn_id not in [t["id"] for t in goal["turns"]]:
        raise KodverkError("That message is not in the open goal.")
    return engine.log.read(plan_log(goal["id"], turn_id))


def settings(engine, given):
    with engine.lock:
        data = engine.store.data
        alerts = data["alerts"]
        for name in ("levels", "shown"):
            if name in given:
                values = given[name]
                if not isinstance(values, list) or not all(isinstance(v, int) and 0 < v < 100 for v in values):
                    raise KodverkError("Use whole numbers from 1 to 99.")
                alerts[name] = sorted(set(values))
        for name in ("app", "mac", "weekly"):
            if name in given:
                alerts[name] = bool(given[name])
        if "manager" in given:
            client, model = given["manager"].get("client"), store.model_name(given["manager"].get("model", ""))
            if client not in store.CLIENTS:
                raise KodverkError("The manager is Claude or Codex.")
            reads = given["manager"].get("notion", data["manager"].get("notion", True))
            data["manager"] = {"client": client, "model": model, "notion": reads is True}
        if "reviewer" in given:
            wanted = {**data["reviewer"], **given["reviewer"]}
            data["reviewer"] = {"on": wanted["on"] is True, **{c: store.model_name(wanted[c]) for c in store.CLIENTS}}
        if given.get("read"):
            alerts["unread"] = 0
        if "banner" in given:
            data["banner"] = ""
        engine.store.save()
    engine.touch()


def save_agent(engine, given):
    with engine.lock:
        old = engine.store.agent(given.get("id"))
        if old and old["on"] and given.get("on") is False:
            engine.remove_agent(old["id"], off=True)
        if old and old["id"] in engine.busy and given.get("client", old["client"]) != old["client"]:
            raise KodverkError("This agent is working. Stop it before you change what it is made from.")
        agent_id = engine.store.save_agent(given)
        client = engine.store.agent(agent_id)["client"]
        with engine.repo.transaction() as registry:
            for task in registry.values():
                # Tasks that have not started simply follow their agent to its new plan.
                if task.get("app") and task.get("agent_id") == agent_id and task["status"] in ("assigned", "paused"):
                    task["agent"] = client
    engine.touch()
    return {"id": agent_id}


def save_note(engine, given):
    engine.store.save_note(given["text"], given.get("id"))
    engine.touch()


def remove_note(engine, given):
    engine.store.remove_note(given["id"])
    engine.touch()


def save_skill(engine, given):
    skill_id = store.save_skill(engine.repo.root, given)
    if "agents" in given:
        with engine.lock:
            for agent in engine.store.data["agents"]:
                has = [s for s in agent["skills"] if s != skill_id]
                agent["skills"] = has + [skill_id] if agent["id"] in given["agents"] else has
            engine.store.save()
    engine.touch()
    return {"id": skill_id}


def remove_skill(engine, given):
    store.remove_skill(engine.repo, given["id"])
    with engine.lock:
        for agent in engine.store.data["agents"]:
            agent["skills"] = [s for s in agent["skills"] if s != given["id"]]
        engine.store.save()
    engine.touch()


def import_skill(engine, given):
    skill_id = store.import_skill(engine.repo.root, given["link"])
    engine.touch()
    return {"id": skill_id}


ACTIONS = {
    "plan": lambda e, g: e.plan(g["goal"], g.get("files", [])),
    "stop-planning": lambda e, g: e.stop_planning(),
    "draft": lambda e, g: e.edit_draft(g["key"], g["values"]),
    "add-draft": lambda e, g: e.add_draft(),
    "remove-draft": lambda e, g: e.remove_draft(g["key"]),
    "start": lambda e, g: e.start(g["checks"], g.get("agents", [])),
    "hire": lambda e, g: e.edit_hire(g["key"], g["values"]),
    "drop-hire": lambda e, g: e.drop_hire(g["key"]),
    "new-goal": lambda e, g: e.new_goal(),
    "open-goal": lambda e, g: e.open_goal(g["goal"]),
    "discard": lambda e, g: e.discard(g["task"]),
    "stop": lambda e, g: e.stop(g["task"]),
    "stop-all": lambda e, g: e.stop_all(),
    "answer": lambda e, g: e.answer(g["task"], g["ask"], g["choice"]),
    "allow-all": lambda e, g: e.allow_all(g["on"] is True),
    "resume": lambda e, g: e.resume(g["task"]),
    "resume-all": lambda e, g: e.resume_all(),
    "reassign": lambda e, g: e.reassign(g["task"], g["agent"]),
    "outside": lambda e, g: e.outside(g["task"], g["allow"] is True),
    "send-back": lambda e, g: e.send_back(g["task"], g["note"], g.get("files", [])),
    "merge": lambda e, g: {"merged": e.merge(g["task"], g.get("anyway") is True)},
    "fix-conflict": lambda e, g: e.fix_conflict(g["task"]),
    "agent": save_agent,
    "remove-agent": lambda e, g: e.remove_agent(g["id"]),
    "note": save_note,
    "remove-note": remove_note,
    "skill": save_skill,
    "remove-skill": remove_skill,
    "import-skill": import_skill,
    "settings": settings,
    "test-alert": lambda e, g: e.alert("Test alert: this is how a limit alert looks"),
}


# These work without an open project. Everything else needs one.
APP_ACTIONS = {
    "sign-in": lambda a, g: a.sign_in(g["client"]),
    "cancel-sign-in": lambda a, g: a.cancel_sign_in(g["client"]),
    "sign-out": lambda a, g: a.sign_out(g["client"]),
    "check-accounts": lambda a, g: a.check_accounts(),
    "connect-notion": lambda a, g: a.connect_notion(g["client"]),
    "cancel-notion": lambda a, g: a.cancel_notion(g["client"]),
    "disconnect-notion": lambda a, g: a.disconnect_notion(g["client"]),
    "check-notion": lambda a, g: a.check_notion(),
    "choose-folder": lambda a, g: a.choose(),
    "folder": lambda a, g: a.select(g["path"]),
    "trust": lambda a, g: a.trust(g["folder"]),
    "forget-folder": lambda a, g: a.forget(g["folder"]),
    "first-version": lambda a, g: a.first_version(g.get("name", ""), g.get("email", "")),
}


class Handler(BaseHTTPRequestHandler):
    server_version = "Kodverk"
    sys_version = ""
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):
        pass  # Requests are not logged, so the token cannot end up in a file.

    def reply(self, code, body=b"", kind="application/json", headers=()):
        if not isinstance(body, bytes):
            body = json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Content-Security-Policy", POLICY)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header("Cache-Control", "no-store")
        for name, value in headers:
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(body)

    def refuse(self, code, message):
        self.close_connection = True
        self.reply(code, {"error": message})

    def cookie(self):
        return f"kodverk_{self.server.server_port}"

    def allowed(self):
        # The host check stops other sites from reaching this server by renaming it.
        if self.headers.get("Host") not in self.server.hosts:
            self.refuse(403, "Open Kodverk from the address it printed.")
            return False
        try:
            jar = SimpleCookie(self.headers.get("Cookie", ""))
        except CookieError:
            jar = {}
        given = jar[self.cookie()].value if self.cookie() in jar else ""
        if not hmac.compare_digest(given.encode(), self.server.token.encode()):
            self.close_connection = True
            page = urlparse(self.path).path == "/"
            if page:
                self.reply(403, b"This Kodverk address has expired. Run 'kodverk ui' again and use the page it opens.",
                           "text/plain; charset=utf-8")
            else:
                self.reply(403, {"error": "Kodverk was restarted. Use the page it opened."})
            return False
        return True

    def do_GET(self):
        url = urlparse(self.path)
        query = parse_qs(url.query)
        if url.path == "/" and "token" in query and self.headers.get("Host") in self.server.hosts:
            if hmac.compare_digest(query["token"][0].encode(), self.server.token.encode()):
                cookie = f"{self.cookie()}={self.server.token}; HttpOnly; SameSite=Strict; Path=/"
                # A page, not a redirect: Strict cookies are not sent on a redirect that began elsewhere.
                self.reply(200, b'<!doctype html><meta http-equiv="refresh" content="0;url=/"><title>Kodverk</title>',
                           "text/html; charset=utf-8", [("Set-Cookie", cookie)])
                return
        if not self.allowed():
            return
        app = self.server.app
        engine = app.engine
        try:
            if url.path == "/api/state":
                self.reply(200, snapshot(app))
            elif url.path == "/api/live":
                self.live(app)
            elif url.path in ("/api/log", "/api/diff") and not engine:
                raise KodverkError("Choose a folder first.")
            elif url.path == "/api/log":
                show, name = next(((show, query[key][0]) for key, show in (("task", task_log), ("plan", planning_log)) if key in query),
                                  (agent_log, query.get("agent", [""])[0]))
                found = show(engine, name)
                self.reply(200, later(found, query["after"][0]) if "after" in query and show is not agent_log else found)
            elif url.path == "/api/skill" and engine:
                self.reply(200, skill_text(engine, query.get("id", [""])[0]))
            elif url.path == "/api/diff":
                self.reply(200, engine.diff(query.get("task", [""])[0]))
            elif url.path == "/api/file" and engine:
                self.attachment(engine.files.path(query.get("id", [""])[0]))
            elif url.path.startswith("/api/"):
                self.refuse(404, "Not found.")
            else:
                self.file(url.path)
        except KodverkError as problem:
            self.refuse(400, str(problem))
        except (BrokenPipeError, ConnectionResetError):
            self.close_connection = True

    def attachment(self, path):
        """Only plain images open in the page. Anything else could hold a script, so it downloads."""
        kind = IMAGES.get(path.suffix.lower())
        self.reply(200, path.read_bytes(), kind or "application/octet-stream",
                   [("Content-Disposition", ("inline" if kind else "attachment") + "; filename*=UTF-8''" + quote(path.name))])

    def attach(self, size):
        """A file's bytes as they are, with its name in the address."""
        engine = self.server.app.engine
        name = parse_qs(urlparse(self.path).query).get("name", [""])[0]
        if not engine or not 0 <= size <= LARGEST:
            # The rest of the request is not read, so this connection cannot be used again.
            self.refuse(400 if not engine else 413, "Choose a folder first." if not engine
                        else f"That file is too large. The limit is {LARGEST // 1_000_000} MB.")
            return
        try:
            self.reply(200, engine.files.add(name, self.rfile, size))
        except KodverkError as problem:
            self.refuse(400, str(problem))
        except OSError as problem:
            self.refuse(500, f"Could not save that file: {problem.strerror or problem}")

    def file(self, path):
        name = path.lstrip("/") or "index.html"
        target = (WEB / name).resolve()
        if not target.is_relative_to(WEB.resolve()) or not target.is_file():
            self.refuse(404, "Not found.")
            return
        kind = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
        kind = {".js": "text/javascript", ".woff2": "font/woff2"}.get(target.suffix, kind)
        self.reply(200, target.read_bytes(), kind + ("; charset=utf-8" if kind.startswith("text/") else ""))

    def live(self, app):
        """Push a fresh snapshot after each change, at most about four times a second."""
        self.close_connection = True
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        seen = -1
        while not app.closed:
            with app.changed:
                if app.version == seen:
                    app.changed.wait(timeout=5)
                seen = app.version
            self.wfile.write(b"data: " + json.dumps(snapshot(app)).encode() + b"\n\n")
            self.wfile.flush()
            time.sleep(.25)

    def do_POST(self):
        if not self.allowed():
            return
        origin = self.headers.get("Origin")
        kind = self.headers.get("Content-Type", "").split(";")[0].strip()
        upload = urlparse(self.path).path == "/api/attach"
        if origin != "http://" + self.headers["Host"] or kind != ("application/octet-stream" if upload else "application/json"):
            self.refuse(403, "This request did not come from the Kodverk page.")
            return
        try:
            size = int(self.headers.get("Content-Length", ""))
        except ValueError:
            size = -1
        if upload:
            self.attach(size)
            return
        if not 0 <= size <= 1_000_000:
            self.refuse(413, "That is too long.")
            return
        name = urlparse(self.path).path.removeprefix("/api/")
        action, on = APP_ACTIONS.get(name), self.server.app
        if not action:
            action, on = ACTIONS.get(name), self.server.app.engine
        try:
            given = json.loads(self.rfile.read(size) or b"{}")
            if not action or not isinstance(given, dict):
                self.refuse(404, "Not found.")
                return
            if not on:
                raise KodverkError("Choose a folder first.")
            self.reply(200, action(on, given) or {})
        except Conflict as problem:
            self.reply(409, {"error": str(problem), "conflict": problem.files})
        except KodverkError as problem:
            self.reply(400, {"error": str(problem)})
        except (KeyError, TypeError, AttributeError, ValueError):
            self.reply(400, {"error": "That request is not valid."})
        except OSError as problem:
            self.reply(500, {"error": f"Could not save that: {problem.strerror or problem}"})


class Server(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, app, port):
        super().__init__(("127.0.0.1", port), Handler)
        self.app = app
        self.token = secrets.token_urlsafe(32)
        self.hosts = {f"127.0.0.1:{self.server_port}", f"localhost:{self.server_port}"}
        self.address = f"http://127.0.0.1:{self.server_port}/?token={self.token}"

    def handle_error(self, request, address):
        pass  # A closed tab ends its live connection. That is not an error.


def serve(directory=".", port=None, browser=True):
    widen_path()
    app = App()
    try:
        app.select(str(Path(directory).resolve()))
    except KodverkError as problem:
        # Started somewhere that cannot be a project. The page asks for a folder.
        if "already open" in str(problem):
            raise
        app.folder = None
    if app.folder and not app.engine and first_version_needed(app.folder) and app.folder not in app.data["trusted"]:
        app.folder = None  # Not a project, just where the terminal happened to be.
    try:
        server = Server(app, PORT if port is None else port)
    except OSError:
        if port is not None:
            raise KodverkError(f"Port {port} is in use. Choose another with --port.") from None
        server = Server(app, 0)
    threading.Thread(target=app.watch, daemon=True).start()
    threading.Thread(target=server.serve_forever, daemon=True).start()
    where = f" for {app.engine.repo.root.name}" if app.engine else ""
    print(f"Kodverk is open{where}\n{server.address}\n"
          "Keep this window open. Press Ctrl-C to stop the agents and close it. Their work is saved.", flush=True)
    if browser:
        webbrowser.open(server.address)
    try:
        while True:
            time.sleep(3600)
    except KeyboardInterrupt:
        print("\nStopping the agents and saving their work…", flush=True)
    finally:
        app.close()
        server.shutdown()
    return 0
