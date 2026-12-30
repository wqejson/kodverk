"""Git operations and the shared task registry."""

import fcntl
import hashlib
import json
import os
import re
import subprocess
import tempfile
from contextlib import contextmanager
from pathlib import Path


class KodverkError(Exception):
    pass


def git(directory, *args):
    result = subprocess.run(["git", "-C", str(directory), *args], capture_output=True, env={**os.environ, "LC_MESSAGES": "C"})
    if result.returncode:
        raise KodverkError(os.fsdecode(result.stderr).strip() or "Git command failed")
    return os.fsdecode(result.stdout).rstrip("\n")


CONFIG = ".kodverk/config.json"
TEMPLATES = {
    "AGENTS.md": """# Working agreements

- Work in the assigned task worktree. Check the branch before editing.
- Only edit paths in the task scope. Ask before expanding it.
- Start with the listed context. Read other files only as needed.
- Report changes, checks and remaining work. Never claim an unrun test passed.
- Leave integration, task transfer and final acceptance to the maintainer.
""",
    "PROJECT.md": "# Project\n\nSummarize the architecture, entry points and verification commands here.\n",
    "DECISIONS.md": "# Decisions\n\nKeep short dated entries explaining each decision and its rationale.\n",
    CONFIG: '{\n  "worktree_parent": null\n}\n',
}


def kept(new, old):
    """Where something is stored. What was saved as AgentRelay stays where it is, so nothing has to be moved."""
    return old if old.exists() and not new.exists() else new


def started(pid):
    """When a process started, so a reused process ID is not mistaken for it."""
    result = subprocess.run(["ps", "-o", "lstart=", "-p", str(pid)], capture_output=True, text=True)
    return result.stdout.strip() if result.returncode == 0 else ""


def record_client(lock, pid):
    """Note which client process a run lock belongs to."""
    lock.seek(0)
    lock.truncate()
    if pid:
        lock.write(json.dumps({"pid": pid, "started": started(pid)}))
    lock.flush()


def survivor(lock):
    """The process ID of a client that is still running, or None."""
    lock.seek(0)
    try:
        client = json.loads(lock.read() or "{}")
        pid, start = client.get("pid"), client.get("started")
    except (ValueError, AttributeError):
        return None
    return pid if pid and start and started(pid) == start else None


class Repository:
    def __init__(self, directory="."):
        version = git(directory, "--version")
        match = re.search(r"git version (\d+)\.(\d+)", version)
        if not match or tuple(map(int, match.groups())) < (2, 36):
            raise KodverkError(f"Git 2.36 or newer is required for worktree list -z. Found {version}.")
        common = git(directory, "rev-parse", "--path-format=absolute", "--git-common-dir")
        self.state = kept(Path(common, "kodverk"), Path(common, "agentrelay"))
        self.registry = self.state / "tasks.json"
        first = git(directory, "worktree", "list", "--porcelain", "-z").split("\0", 1)[0]
        self.root = Path(first.removeprefix("worktree "))
        if git(directory, "rev-parse", "--is-inside-work-tree") != "true":
            raise KodverkError("Run kodverk inside a non-bare Git working tree.")

    def init(self, quiet=False):
        say = (lambda *_: None) if quiet else print
        self.state.mkdir(mode=0o700, exist_ok=True)
        with self.transaction(initializing=True):
            for name, content in TEMPLATES.items():
                path = self.config() if name == CONFIG else self.root / name
                if path.parent.is_symlink():
                    raise KodverkError(f"Refusing to initialize through {path.parent}")
                path.parent.mkdir(exist_ok=True)
                try:
                    with path.open("x", encoding="utf8") as handle:
                        handle.write(content)
                    say(f"Created {path.relative_to(self.root)}")
                except FileExistsError:
                    say(f"Kept {path.relative_to(self.root)}")
        say(f"Registry: {self.registry}")
        say("Review and commit project guidance before starting a new worktree.")

    @contextmanager
    def transaction(self, initializing=False, readonly=False):
        if not initializing and not self.registry.is_file():
            raise KodverkError("Run 'kodverk init' in this repository first.")
        with (self.state / "registry.lock").open("r" if readonly else "a") as lock:
            fcntl.flock(lock, fcntl.LOCK_SH if readonly else fcntl.LOCK_EX)
            if self.registry.exists():
                data = json.loads(self.registry.read_text(encoding="utf8"))
                if not isinstance(data, dict) or data.get("version") != 1 or not isinstance(data.get("tasks"), dict):
                    raise KodverkError("Invalid or incompatible Kodverk registry.")
                before = json.dumps(data)
            else:
                data = {"version": 1, "tasks": {}}
                before = None
            yield data["tasks"]
            if not readonly and json.dumps(data) != before:
                self.save(data)

    @contextmanager
    def run_lock(self, task_id):
        if not re.fullmatch(r"(KV|AR)-[0-9]+", task_id):
            raise KodverkError(f"Unknown task {task_id}")
        if not self.registry.is_file():
            raise KodverkError("Run 'kodverk init' in this repository first.")
        # Never unlink the file. Every process must lock the same inode.
        with (self.state / f"{task_id}.run.lock").open("a+") as lock:
            busy = KodverkError(f"{task_id} already has an active kodverk run. Exit the client first.")
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise busy from None
            # Kodverk holds the lock, not the client. If Kodverk itself was killed, the
            # client may have outlived it, so its recorded identity still counts.
            if survivor(lock):
                raise busy
            record_client(lock, None)
            yield lock

    def save(self, data):
        with tempfile.NamedTemporaryFile(dir=self.state, delete=False) as tmp:
            try:
                tmp.write((json.dumps(data, indent=2) + "\n").encode("utf8"))
                tmp.flush()
                os.fsync(tmp.fileno())
                os.replace(tmp.name, self.registry)
            finally:
                Path(tmp.name).unlink(missing_ok=True)

    def config(self):
        return kept(self.root / CONFIG, self.root / ".agentrelay/config.json")

    def worktree_path(self, task_id):
        config = self.config()
        options = json.loads(config.read_text(encoding="utf8")) if config.exists() else {}
        if not isinstance(options, dict):
            raise KodverkError(f"Expected an object in {config.relative_to(self.root)}")
        parent = os.environ.get("KODVERK_WORKTREE_PARENT") or options.get("worktree_parent")
        if parent is None:
            parent = self.root.parent / (self.root.name + "-worktrees")
        elif not isinstance(parent, str) or not parent:
            raise KodverkError("worktree_parent must be a directory path or null.")
        else:
            parent = self.root / Path(parent).expanduser()
        path = (parent / task_id / self.root.name).resolve()
        if path.is_relative_to(self.root):
            raise KodverkError("Choose a worktree_parent outside the main checkout.")
        return path

    def start(self, task, tasks):
        # A crash can occur after Git completes but before the registry update.
        # Only reconnect to a checkout that matches our saved intent.
        pending = task.get("starting")
        if pending:
            path = Path(pending["worktree"])
            if (path / ".git").is_file():
                try:
                    common = git(path, "rev-parse", "--path-format=absolute", "--git-common-dir")
                    index = Path(git(path, "rev-parse", "--absolute-git-dir")) / "index"
                    if (Path(common).resolve() == self.state.parent.resolve()
                            and index.is_file()
                            and git(path, "branch", "--show-current") == pending["branch"]
                            and Path(git(path, "rev-parse", "--show-toplevel")).resolve() == path):
                        task.update(task.pop("starting"))
                        return
                except KodverkError:
                    pass  # Incomplete checkout. Leave it untouched.
        try:
            base = git(self.root, "rev-parse", "--verify", "HEAD")
        except KodverkError:
            raise KodverkError("Create an initial commit before starting a task.") from None
        ref = git(self.root, "rev-parse", "--symbolic-full-name", "HEAD")
        base_branch = ref.removeprefix("refs/heads/") if ref.startswith("refs/heads/") else None
        branches = set(git(self.root, "for-each-ref", "--format=%(refname)", "refs/heads").splitlines())
        registered = set(git(self.root, "worktree", "list", "--porcelain", "-z").split("\0"))
        attempt = 1
        while True:
            name = task["id"] if attempt == 1 else f"{task['id']}-{attempt}"
            path = self.worktree_path(name)
            branch = "kodverk/" + name
            if (not path.exists() and f"worktree {path}" not in registered
                    and "refs/heads/" + branch not in branches):
                break
            attempt += 1
        task["starting"] = dict(worktree=str(path), branch=branch, base_commit=base,
                                base_branch=base_branch)
        self.save({"version": 1, "tasks": tasks})
        git(self.root, "worktree", "add", "-b", branch, str(path), base)
        task.update(task.pop("starting"))


def dependencies(root):
    """Installed packages that Git ignores, so a fresh copy of the project lacks them."""
    names = git(root, "ls-files", "--others", "--ignored", "--exclude-standard", "--directory", "-z").split("\0")
    return [name.rstrip("/") for name in names if name.endswith("node_modules/") and not (Path(root) / name.rstrip("/")).is_symlink()]


def ignored(directory, name):
    try:
        git(directory, "check-ignore", "--quiet", "--", name)
        return True
    except KodverkError:
        return False


def replace_missing_base(task, replacement):
    """Validate the local branch before using it for scope or saving it."""
    path = task["worktree"]
    current = task.get("base_branch")
    branches = git(path, "for-each-ref", "--format=%(refname)", "refs/heads").splitlines()
    if not current or "refs/heads/" + current in branches:
        raise KodverkError("--base is only available when the recorded base branch is missing.")
    ref = "refs/heads/" + replacement
    if ref not in branches or replacement == task["branch"]:
        raise KodverkError("Choose an existing local base branch other than the task branch.")
    try:
        git(path, "merge-base", "--is-ancestor", task["base_commit"], ref)
    except KodverkError:
        raise KodverkError("The replacement base must contain the original starting commit.") from None
    task["base_branch"] = replacement


def comparison_base(path, branch):
    """Use a fetched upstream only when it contains the entire local base."""
    ref = "refs/heads/" + branch
    local = git(path, "rev-parse", "--verify", ref)
    upstream = git(path, "for-each-ref", "--format=%(upstream)", ref)
    if upstream:
        try:
            remote = git(path, "rev-parse", "--verify", upstream)
            if remote != local and git(path, "merge-base", local, remote) == local:
                local = remote
        except KodverkError:
            # A missing or unrelated upstream cannot establish any shared work.
            pass
    return git(path, "merge-base", "HEAD", local), local


def integrated_early(path, task, base, local):
    """This task's own commits that its base branch already contains.

    A diff against the merge base cannot show them. A commit is the task's own when
    it is on the branch's first-parent line but not the base's, or when the branch's
    reflog shows it was made there. Commits that arrived by syncing are neither.
    """
    since = "^" + task["base_commit"]
    line = git(path, "rev-list", "--first-parent", "HEAD", since).split()
    shared = set(git(path, "rev-list", "--first-parent", local, since).split())
    own = {commit for commit in line if commit not in shared}
    try:
        log = git(path, "reflog", "show", "--format=%H %gs", "refs/heads/" + task["branch"], "--")
    except KodverkError:
        log = ""  # Reflogs can be disabled or expire.
    own.update(entry.split(" ", 1)[0] for entry in log.splitlines()
               if re.match(r"\S+ (commit|cherry-pick|revert|rebase[^:]*\((pick|reword|edit|squash|fixup|continue)\))", entry))
    return [commit for commit in git(path, "rev-list", base, since).split() if commit in own]


def inspect_tree(task, *, strict=False, reviewed=None):
    """Include staged, unstaged, committed and new files."""
    path = Path(task["worktree"])
    if not path.is_dir() or Path(git(path, "rev-parse", "--show-toplevel")).resolve() != path:
        raise KodverkError(f"Missing task worktree: {path}")
    branch = git(path, "branch", "--show-current") or None
    gitdir = Path(git(path, "rev-parse", "--absolute-git-dir"))
    rebasing = any((gitdir / d).exists() for d in ("rebase-merge", "rebase-apply"))
    warnings = []
    if rebasing:
        warnings.append("Rebase in progress. Inspect git status before continuing.")
    if branch != task["branch"]:
        warnings.append(f"Expected {task['branch']}, found {branch or 'detached HEAD'}.")
    if strict and warnings:
        raise KodverkError(" ".join(warnings))
    # Once reviewed, pin the comparison so integrating into main cannot
    # invalidate an unchanged submission. Legacy tasks have no branch recorded.
    base = reviewed.get("base", task["base_commit"]) if reviewed else task["base_commit"]
    early = reviewed.get("early", []) if reviewed else []
    if not reviewed and task.get("base_branch"):
        try:
            base, local = comparison_base(path, task["base_branch"])
            early = integrated_early(path, task, base, local)
        except KodverkError:
            if strict:
                raise KodverkError(f"Cannot determine the merge base with {task['base_branch']}. "
                                 "If that branch was deleted, retry finish with --base BRANCH.") from None
            warnings.append("Merge base unavailable. Comparing against the original start commit.")
    head = git(path, "rev-parse", "HEAD")
    if strict and not reviewed and early and base == head:
        raise KodverkError("The base already contains the task HEAD. An empty diff cannot "
                         "verify scope. Review the commits from the original start before "
                         "closing this task.")
    names = set()
    for args in [
        ("diff", "--no-renames", "--name-only", "-z", base, "HEAD", "--"),
        ("diff", "--no-renames", "--name-only", "-z", base, "--"),
        ("diff", "--cached", "--no-renames", "--name-only", "-z", base, "--"),
        ("ls-files", "--others", "--exclude-standard", "-z"),
    ]:
        names.update(git(path, *args).split("\0"))
    for commit in early:
        names.update(git(path, "diff-tree", "--no-commit-id", "--no-renames", "--name-only",
                         "-r", "-c", "-z", commit).split("\0"))
    names.discard("")
    result = {"base": base, "head": head, "files": sorted(names),
              "branch": branch, "rebasing": rebasing, "warnings": warnings}
    if early:
        result["early"] = early
    if strict:
        result["dirty"] = bool(git(path, "status", "--porcelain", "-z", "--untracked-files=normal"))
        # Detect post-review edits even if the set of changed names is identical.
        digest = hashlib.sha256()
        staged = git(path, "diff", "--cached", "--raw", "--no-abbrev", "-z", "HEAD", "--")
        digest.update(os.fsencode(staged))
        for name in sorted(names):
            file = path / name
            digest.update(os.fsencode(name) + b"\0")
            if any((path / p).is_symlink() for p in file.relative_to(path).parents):
                raise KodverkError(f"Symlinked parent of {name}")
            if file.is_symlink():
                digest.update(b"link:" + os.fsencode(os.readlink(file)))
            elif file.is_file():
                digest.update(str(file.stat().st_mode).encode())
                with file.open("rb") as stream:
                    for chunk in iter(lambda: stream.read(65536), b""):
                        digest.update(chunk)
            else:
                digest.update(b"absent or directory")
        result["fingerprint"] = digest.hexdigest()
    return result
