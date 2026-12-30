"""What Kodverk knows before a project is open: accounts, folders and trust."""

import json
import os
import pty
import subprocess
import threading
import time
from pathlib import Path

from . import notion, runner
from .engine import Engine
from .repository import KodverkError, Repository, git, kept
from .store import write_private

SIGN_IN_TIME = 10 * 60
MANY_FILES = 5000
# Files a repository can use to run programs through a client without anyone being asked.
OWN_SETTINGS = (".claude/settings.json", ".claude/settings.local.json", ".mcp.json", ".codex")
# Never part of a first version that Kodverk saves for someone new to Git.
PRIVATE_FILES = (".env", ".env.*", "!.env.example", "*.pem", "*.key", "*.p12", "id_rsa*", "id_ed25519*", ".DS_Store")
SIGN_IN = {"codex": ["login", "-c", 'forced_login_method="chatgpt"'], "claude": ["auth", "login", "--claudeai"]}
SIGN_OUT = {"codex": ["logout"], "claude": ["auth", "logout"]}


class App:
    """Holds the open project, if any. Nothing in a folder is used before it is trusted."""

    def __init__(self, home=None):
        self.home = Path(home or os.environ.get("KODVERK_HOME") or kept(Path.home() / ".kodverk", Path.home() / ".agentrelay"))
        self.home.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.path = self.home / "home.json"
        self.data = {"version": 1, "trusted": [], "recent": []}
        if self.path.exists():
            try:
                self.data.update(json.loads(self.path.read_text(encoding="utf8")))
            except (ValueError, TypeError):
                raise KodverkError(f"Cannot read {self.path}. Move it aside to start fresh.") from None
        self.lock = threading.RLock()
        self.engine = None
        self.folder = None  # The chosen folder, as text. Its project may not be open yet.
        self.accounts = {name: {"state": "checking", "text": ""} for name in runner.NAMES}
        self.signing = {}  # client -> the running official sign-in
        self.notion = {name: {"state": "checking", "text": ""} for name in runner.NAMES}
        self.connecting = {}  # client -> its running sign-in to Notion
        self.choosing = threading.Lock()
        self.version = 0
        self.changed = threading.Condition()
        self.closed = False

    def touch(self):
        with self.changed:
            self.version += 1
            self.changed.notify_all()

    def save(self):
        write_private(self.path, json.dumps(self.data, indent=1) + "\n")

    # Accounts. The clients sign themselves in and keep their own credentials.

    def check_accounts(self):
        threads = [threading.Thread(target=self.check_account, args=(name,), daemon=True) for name in runner.NAMES]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()

    def check_account(self, name):
        if name in self.signing:
            return
        try:
            runner.find(name)
        except KodverkError:
            found = {"state": "missing", "text": ""}
        else:
            try:
                # Run outside the chosen folder, whose settings are not trusted yet.
                runner.verify_login(name, self.home)
                found = {"state": "in", "text": ""}
            except KodverkError as problem:
                known = str(problem).startswith("Cannot verify")
                found = {"state": "out", "text": "" if known else str(problem).replace(" Worker not started.", "")}
        with self.lock:
            if name not in self.signing:
                self.accounts[name] = found
                self.share_accounts()
        self.touch()

    def share_accounts(self):
        if self.engine:
            self.engine.signed_out = {n for n, a in self.accounts.items() if a["state"] in ("out", "missing", "waiting")}
            self.engine.notion = {n for n, a in self.notion.items() if a["state"] == "on"}
            self.engine.wake.set()

    def sign_in(self, name):
        if name not in runner.NAMES:
            raise KodverkError("Sign in to Claude or Codex.")
        with self.lock:
            if name in self.signing:
                return
            # What it prints holds a one-time address, so it is read and thrown away.
            process = subprocess.Popen([runner.find(name), *SIGN_IN[name]], cwd=self.home, env=runner.client_environment(),
                                       stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                       start_new_session=True)
            self.signing[name] = process
            self.accounts[name] = {"state": "waiting", "text": ""}
            self.share_accounts()
        threading.Thread(target=self.finish_sign_in, args=(name, process), daemon=True).start()
        self.touch()

    def finish_sign_in(self, name, process):
        from .workers import stop_group
        late = False
        try:
            process.wait(timeout=SIGN_IN_TIME)
        except subprocess.TimeoutExpired:
            late = True
        stop_group(process, patient=False)
        process.stdin.close()
        with self.lock:
            cancelled = self.signing.pop(name, None) is not process
        self.check_account(name)
        if not cancelled and self.accounts[name]["state"] == "out" and not self.accounts[name]["text"]:
            self.accounts[name] = {"state": "out", "text": "The sign-in took too long. Try again." if late else "The sign-in did not finish. Try again."}
            self.touch()

    def cancel_sign_in(self, name):
        with self.lock:
            process = self.signing.pop(name, None)
        if process:
            from .workers import stop_group
            stop_group(process, patient=False)
            self.check_account(name)

    def sign_out(self, name):
        """The client's own sign-out. It applies to the whole computer, not only to Kodverk."""
        if name not in runner.NAMES:
            raise KodverkError("Sign out of Claude or Codex.")
        with self.lock:
            if name in self.signing:
                raise KodverkError("Cancel the sign-in first.")
            engine = self.engine
            if engine:
                with engine.lock:
                    using = [a for a in engine.store.data["agents"] if a["id"] in engine.busy and a["client"] == name]
                    if using or engine.planning and engine.store.data["manager"]["client"] == name:
                        raise KodverkError(f"{runner.NAMES[name]} is working. Stop it first, then sign out.")
                    engine.signed_out = engine.signed_out | {name}  # Nothing new starts meanwhile.
            try:
                result = subprocess.run([runner.find(name), *SIGN_OUT[name]], cwd=self.home, env=runner.client_environment(),
                                        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=30)
                failed = result.returncode != 0
            except subprocess.TimeoutExpired:
                failed = True
        self.check_account(name)
        if failed or self.accounts[name]["state"] == "in":
            raise KodverkError(f"{runner.NAMES[name]} did not sign out. Try again, or run '{name} {' '.join(SIGN_OUT[name])}' in Terminal.")

    # Notion. Each client signs in to it by itself, on Notion's own page.

    def ask_client(self, name, args, limit=40):
        return subprocess.run([runner.find(name), *args], cwd=self.home, env=runner.client_environment(), stdin=subprocess.DEVNULL,
                              capture_output=True, text=True, timeout=limit)

    def check_notion(self, names=None):
        threads = [threading.Thread(target=self.check_one_notion, args=(name,), daemon=True) for name in names or runner.NAMES]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()

    def check_one_notion(self, name):
        if name in self.connecting:
            return
        try:
            result = self.ask_client(name, notion.commands(name)["check"])
            on = notion.connected(name, result.returncode, result.stdout)
        except (KodverkError, OSError, subprocess.TimeoutExpired):
            on = None
        with self.lock:
            if name not in self.connecting:
                self.notion[name] = {"state": {True: "on", False: "off", None: "unknown"}[on], "text": ""}
                self.share_accounts()
        self.touch()

    def connect_notion(self, name):
        if name not in runner.NAMES:
            raise KodverkError("Connect Notion to Claude or Codex.")
        with self.lock:
            if name in self.connecting:
                return
            steps = notion.commands(name)
            if steps["before"]:
                self.ask_client(name, steps["before"])  # It fails when it is there already, which is fine.
            # Claude Code only opens the browser for a terminal. What it prints holds a one-time address, so it is thrown away.
            screen, side = pty.openpty()
            try:
                process = subprocess.Popen([runner.find(name), *steps["in"]], cwd=self.home, env=runner.client_environment(),
                                           stdin=side, stdout=side, stderr=side, start_new_session=True)
            except (KodverkError, OSError):
                os.close(screen)
                raise
            finally:
                os.close(side)
            self.connecting[name] = process
            self.notion[name] = {"state": "waiting", "text": ""}
            self.share_accounts()
        threading.Thread(target=drain, args=(screen,), daemon=True).start()
        threading.Thread(target=self.finish_notion, args=(name, process), daemon=True).start()
        self.touch()

    def finish_notion(self, name, process):
        from .workers import stop_group
        late = False
        try:
            process.wait(timeout=SIGN_IN_TIME)
        except subprocess.TimeoutExpired:
            late = True
        stop_group(process, patient=False)
        with self.lock:
            cancelled = self.connecting.get(name) is not process
            if not cancelled:
                del self.connecting[name]
        if cancelled:
            return
        self.check_one_notion(name)
        if self.notion[name]["state"] != "on":
            self.notion[name] = {"state": "off", "text": "Connecting took too long. Try again." if late else "Notion was not connected. Try again."}
            self.touch()

    def cancel_notion(self, name):
        with self.lock:
            process = self.connecting.pop(name, None)
        if process:
            from .workers import stop_group
            stop_group(process, patient=False)
            self.check_one_notion(name)

    def disconnect_notion(self, name):
        if name not in runner.NAMES:
            raise KodverkError("Disconnect Notion from Claude or Codex.")
        with self.lock:
            if name in self.connecting:
                raise KodverkError("Cancel connecting first.")
            engine = self.engine
            if engine:
                with engine.lock:
                    if any(a["id"] in engine.busy and a["client"] == name and "notion" in a["perms"] for a in engine.store.data["agents"]):
                        raise KodverkError(f"A {runner.NAMES[name]} agent that uses Notion is working. Stop it first.")
            for step in notion.commands(name)["out"]:
                self.ask_client(name, step)
        self.check_one_notion(name)
        if self.notion[name]["state"] == "on":
            raise KodverkError(f"{runner.NAMES[name]} is still connected to Notion. Try again.")

    # Folders

    def choose(self):
        """The system's own folder window. A web page cannot learn a folder's path."""
        if os.uname().sysname != "Darwin":
            raise KodverkError("Type the folder's path instead.")
        if not self.choosing.acquire(blocking=False):
            raise KodverkError("The folder window is already open. It may be behind this one.")
        try:
            script = ["activate", 'POSIX path of (choose folder with prompt "Choose the project folder your agents will work in")']
            result = subprocess.run(["osascript", *(part for line in script for part in ("-e", line))],
                                    stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=600)
        except subprocess.TimeoutExpired:
            return
        finally:
            self.choosing.release()
        if result.returncode:
            if "-128" in result.stderr:
                return  # Cancelled.
            raise KodverkError("The folder window could not open. Type the folder's path instead.")
        self.select(result.stdout.rstrip("\n"))

    def select(self, given):
        """Point at a folder. Until it is trusted, only its location is looked up."""
        if not isinstance(given, str) or not given.strip() or "\0" in given:
            raise KodverkError("Choose a folder first.")
        path = Path(given.strip()).expanduser()
        if not path.is_absolute():
            raise KodverkError("Use the full path, for example ~/projects/my-app.")
        path = path.resolve()
        if not path.is_dir():
            raise KodverkError(f"There is no folder at {path}.")
        if path == Path.home().resolve() or path in Path.home().resolve().parents:
            raise KodverkError("That is not one project. Choose the folder of a single project.")
        root = str(project_root(path) or path)
        with self.lock:
            if self.engine and str(self.engine.repo.root) == root:
                self.folder = root
                return
            if self.engine and (self.engine.runs or self.engine.planning):
                raise KodverkError("Agents are working in the current folder. Stop them first, then switch.")
            self.leave()
            self.folder = root
            if root in self.data["trusted"]:
                self.open()
        self.touch()

    def trust(self, folder):
        """The person's explicit yes, for exactly the folder that was on the screen."""
        with self.lock:
            if not self.folder or folder != self.folder:
                raise KodverkError("The folder changed. Look at it again.")
            if folder not in self.data["trusted"]:
                self.data["trusted"].append(folder)
                self.save()
            self.open()
        self.touch()

    def forget(self, folder):
        with self.lock:
            if self.engine and str(self.engine.repo.root) == folder:
                raise KodverkError("This folder is open. Switch to another one first.")
            for key in ("trusted", "recent"):
                self.data[key] = [f for f in self.data[key] if f != folder]
            self.save()
            if self.folder == folder:
                self.folder = None
        self.touch()

    def open(self):
        """Open the trusted folder, unless it still needs a first version."""
        if self.engine or first_version_needed(self.folder):
            return
        repo = Repository(self.folder)
        if not repo.registry.is_file():
            repo.init(quiet=True)
        engine = Engine(self.folder)
        engine.on_change = self.touch
        self.engine = engine
        self.share_accounts()
        engine.open()
        self.data["recent"] = [self.folder, *(f for f in self.data["recent"] if f != self.folder)][:8]
        self.save()

    def leave(self):
        if self.engine:
            self.engine.close()
            self.engine.only.close()
            self.engine = None

    def first_version(self, name="", email=""):
        """Git needs one commit to copy a project from. Only for folders without any."""
        with self.lock:
            folder = self.folder
            if not folder or folder not in self.data["trusted"]:
                raise KodverkError("Trust the folder first.")
            if not first_version_needed(folder):
                return self.open()
            count = 0
            for _, folders, files in os.walk(folder):
                folders[:] = [f for f in folders if f not in (".git", "node_modules")]
                count += len(files)
                if count > MANY_FILES:
                    raise KodverkError(f"This folder has more than {MANY_FILES} files. Choose a smaller project folder, or set up Git there yourself.")
            if project_root(Path(folder)) is None:
                git(folder, "init", "--quiet", "--initial-branch=main")
            if not identity(folder):
                name, email = str(name).strip(), str(email).strip()
                if not name or "@" not in email or "\n" in name + email:
                    raise KodverkError("Fill in your name and email. Git writes them on each version.")
                git(folder, "config", "user.name", name)
                git(folder, "config", "user.email", email)
            exclude = Path(git(folder, "rev-parse", "--path-format=absolute", "--git-path", "info/exclude"))
            exclude.parent.mkdir(exist_ok=True)
            kept = exclude.read_text(encoding="utf8") if exclude.exists() else ""
            if PRIVATE_FILES[-2] not in kept.split("\n"):
                exclude.write_text(kept.rstrip("\n") + "\n" + "\n".join(PRIVATE_FILES) + "\n", encoding="utf8")
            git(folder, "add", "--all")
            git(folder, "-c", "commit.gpgsign=false", "commit", "--quiet", "--allow-empty", "-m", "First version")
            self.open()
        self.touch()

    def describe(self):
        """The setup screen's data."""
        folder = self.folder
        chosen = None
        if folder:
            trusted = folder in self.data["trusted"]
            chosen = {"path": folder, "name": Path(folder).name, "trusted": trusted, "open": bool(self.engine),
                      "settings": [name for name in OWN_SETTINGS if Path(folder, name).exists()],
                      "first": not self.engine and first_version_needed(folder),
                      "identity": bool(self.engine) or identity(folder)}
        return {"accounts": {k: dict(v) for k, v in self.accounts.items()}, "notion": {k: dict(v) for k, v in self.notion.items()}, "folder": chosen, "home": str(Path.home()),
                "window": os.uname().sysname == "Darwin",
                "recent": [{"path": f, "name": Path(f).name} for f in self.data["recent"] if f != folder and Path(f).is_dir()]}

    def watch(self):
        while not self.closed:
            self.check_accounts()
            # Asking Notion once is enough, unless it could not be reached.
            open_questions = [name for name, found in self.notion.items() if found["state"] in ("checking", "unknown")]
            if open_questions:
                self.check_notion(open_questions)
            for _ in range(300):
                if self.closed:
                    return
                time.sleep(1)

    def close(self):
        self.closed = True
        for name in list(self.signing):
            self.cancel_sign_in(name)
        for name in list(self.connecting):
            self.cancel_notion(name)
        with self.lock:
            self.leave()
        self.touch()


def drain(screen):
    """Read what a sign-in prints, so it never waits for a reader, and forget it."""
    try:
        while os.read(screen, 4096):
            pass
    except OSError:
        pass  # The end, on some systems.
    os.close(screen)


def project_root(path):
    """The main checkout this folder belongs to, or None when Git does not know it."""
    try:
        return Repository(path).root.resolve()
    except KodverkError as problem:
        if "Git 2.36" in str(problem) or "non-bare" in str(problem):
            raise
        if "not a git repository" not in str(problem):
            raise KodverkError(f"Git cannot use this folder: {problem}") from None
        return None


def first_version_needed(folder):
    try:
        git(folder, "rev-parse", "--verify", "--quiet", "HEAD")
        return False
    except KodverkError:
        return True


def identity(folder):
    try:
        return bool(git(folder, "config", "user.name") and git(folder, "config", "user.email"))
    except KodverkError:
        return False
