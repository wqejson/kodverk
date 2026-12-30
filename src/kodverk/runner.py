"""Find, verify and launch the signed-in clients. Never handle their credentials."""

import json
import os
import shutil
import signal
import subprocess
from pathlib import Path

from .repository import KodverkError, record_client

NAMES = {"codex": "Codex", "claude": "Claude"}
LOGIN = {"codex": "codex login with ChatGPT",
         "claude": "claude auth login with a Claude subscription"}
# Settings that move Claude Code from the subscription to a key, helper or gateway.
KEY_SETTINGS = ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_BASE_URL",
                "ANTHROPIC_CUSTOM_HEADERS", "CLAUDE_CODE_OAUTH_TOKEN", "CLAUDE_CODE_USE_")


def client_environment():
    # Suppress inherited keys, gateways, alternate providers and OAuth overrides.
    # Keep the clients' normal login directories and terminal environment.
    prefixes = ("ANTHROPIC_", "CLAUDE_CODE_", "OPENAI_", "CODEX_", "AZURE_OPENAI_")
    return {key: value for key, value in os.environ.items()
            if key == "CODEX_HOME" or not key.startswith(prefixes)}


def subscription(agent, status):
    if status.returncode:
        return False
    if agent == "codex":
        # The official CLI writes its status to stderr on some releases.
        lines = (status.stdout + "\n" + status.stderr).splitlines()
        messages = [line.strip() for line in lines if line.strip().startswith("Logged in")]
        return messages == ["Logged in using ChatGPT"]
    try:
        data = json.loads(status.stdout)
    except ValueError:
        return False
    return (isinstance(data, dict) and data.get("loggedIn") is True
            and data.get("authMethod") == "claude.ai"
            and data.get("apiProvider") == "firstParty"
            and data.get("subscriptionType") in ("pro", "max", "ultra", "team", "enterprise")
            and not data.get("apiKeySource"))


def configured_key(directories):
    """Name a key or helper in Claude Code settings. The login check ignores these."""
    home = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")
    files = [home / "settings.json"]
    for directory in directories:
        files += [Path(directory) / ".claude" / name for name in ("settings.json", "settings.local.json")]
    for file in files:
        try:
            data = json.loads(file.read_text(encoding="utf8"))
        except (OSError, ValueError):
            continue  # Missing, or unusable by Claude Code too.
        if not isinstance(data, dict):
            continue
        if data.get("apiKeyHelper"):
            return f"apiKeyHelper in {file}"
        variables = data.get("env")
        for name in variables if isinstance(variables, dict) else ():
            if name.startswith(KEY_SETTINGS):
                return f"{name} in {file}"
    return None


def widen_path():
    """Add the usual install folders, so a client installed a minute ago is found too."""
    known = os.environ.get("PATH", "").split(os.pathsep)
    usual = [str(Path.home() / ".local/bin"), "/opt/homebrew/bin", "/usr/local/bin"]
    os.environ["PATH"] = os.pathsep.join(known + [p for p in usual if p not in known and os.path.isdir(p)])


def find(agent):
    executable = shutil.which(agent) if agent in NAMES else None
    if not executable:
        raise KodverkError(f"Cannot find {agent} on PATH. Install it or open a new terminal.")
    return os.path.abspath(executable)


def client(agent):
    """The command and options shared by every use of a client."""
    if agent == "codex":
        return [find(agent), "-c", 'model_provider="openai"']
    return [find(agent), "--settings", '{"forceLoginMethod":"claudeai"}']


def verify_login(agent, cwd, *directories):
    """Refuse to start anything that would not use the person's subscription."""
    check = ["login", "status"] if agent == "codex" else ["auth", "status", "--json"]
    try:
        status = subprocess.run([*client(agent), *check], cwd=cwd, env=client_environment(),
                                stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=20)
    except subprocess.TimeoutExpired:
        raise KodverkError(f"{agent} login check timed out. Worker not started.") from None
    if not subscription(agent, status):
        raise KodverkError(f"Cannot verify subscription login. Use {LOGIN[agent]}. Worker not started.")
    if agent == "claude":
        found = configured_key([cwd, *directories])
        if found:
            raise KodverkError(f"Found {found}. It would replace your subscription login. "
                             "Remove it and try again. Worker not started.")


def launch(task, prompt, lock, root):
    """Run the interactive client in this terminal while Kodverk holds the task lock."""
    agent = task["agent"]
    cwd = task["worktree"]
    command = client(agent)
    verify_login(agent, cwd, root)
    if agent == "codex":
        command += ["-c", 'forced_login_method="chatgpt"', "--no-daemon"]
    child = None

    def forward(number, _):
        if child and child.poll() is None:
            child.send_signal(number)

    # The terminal sends Ctrl-C to the client as well, so Kodverk only has to survive
    # it. A handler, unlike SIG_IGN, is not passed on to the client.
    for number in (signal.SIGINT, signal.SIGQUIT):
        signal.signal(number, lambda *_: None)
    for number in (signal.SIGTERM, signal.SIGHUP):
        signal.signal(number, forward)
    # Open files are not inherited, so nothing the client starts can keep the lock.
    child = subprocess.Popen([*command, prompt], cwd=cwd, env=client_environment())
    record_client(lock, child.pid)
    code = child.wait()
    return 128 - code if code < 0 else code
