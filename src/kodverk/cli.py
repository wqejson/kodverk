"""Command-line interface for the local coordinator."""

import argparse
import json
import signal
import sys
from contextlib import nullcontext
from pathlib import Path

from . import prompts, runner, server, tasks
from .repository import KodverkError, Repository


def parser():
    cli = argparse.ArgumentParser(prog="kodverk", description=__doc__)
    commands = cli.add_subparsers(dest="command", required=True)

    def command(name, description, *, task=False):
        sub = commands.add_parser(name, help=description, description=description)
        if task:
            sub.add_argument("id", type=str.upper)
        return sub

    ui = command("ui", "Open Kodverk in your browser. This is all most people need.")
    ui.add_argument("--port", type=int, help="Use this port.")
    ui.add_argument("--no-browser", action="store_true", help="Only print the address.")
    command("init", "Initialize the main checkout without replacing files.")
    command("plan", "Print a decomposition prompt.").add_argument("goal")
    command("import", "Load a JSON task array. Use - for stdin.").add_argument("file")
    create = command("create", "Create a task.")
    create.add_argument("title")
    create.add_argument("--goal")
    create.add_argument("--agent", choices=tasks.AGENTS)
    scope = create.add_mutually_exclusive_group(required=True)
    scope.add_argument("--scope", nargs="+", help="Literal files and directory/ paths.")
    scope.add_argument("--read-only", action="store_true")
    for name in ("context", "acceptance", "verify"):
        create.add_argument("--" + name, action="append", help="Repeat for multiple entries.")
    command("list", "List tasks.").add_argument("--json", action="store_true")
    command("show", "Show a complete JSON record.", task=True)
    command("assign", "Assign an unstarted task.", task=True).add_argument("agent", choices=tasks.AGENTS)
    command("start", "Reserve scope and create or resume a worktree.", task=True)
    command("extend", "Reserve additional paths.", task=True).add_argument("scope", nargs="+")
    command("prompt", "Print a prompt for the active worker.", task=True)
    command("run", "Open the assigned subscription CLI in the active worktree.", task=True)
    command("handoff", "Print a Markdown handoff with Git evidence.", task=True)
    for name, help_text in [
        ("checkpoint", "Save progress without changing ownership."),
        ("pause", "Stop work while reserving paths."),
        ("transfer", "Switch agents after stopping the old worker."),
        ("finish", "Submit results for human review."),
    ]:
        sub = command(name, help_text, task=True)
        if name == "transfer":
            sub.add_argument("agent", choices=tasks.AGENTS)
        if name == "finish":
            sub.add_argument("--allow-dirty", action="store_true", help="Submit uncommitted changes.")
            sub.add_argument("--base", help="Replacement local branch if the original base was deleted.")
        sub.add_argument("--summary", required=name in ("finish", "checkpoint"), default="Unknown")
        sub.add_argument("--tests", required=name == "finish", default="Unknown")
        sub.add_argument("--remaining", default="None reported" if name == "finish" else "Unknown")
    done = command("done", "Accept reviewed work and release its scope.", task=True)
    done.add_argument("--allow-dirty", action="store_true", help="Accept uncommitted changes.")
    command("cancel", "Release scope and keep files and branch.", task=True)
    return cli


def row(task):
    return f"{task['id']:<9}{(task['agent'] or '-'):<10}{task['status']:<15}{task['title']}"


def dispatch(repo, registry, args):
    action = args.command
    if action == "list":
        if args.json:
            return json.dumps(list(registry.values()), indent=2)
        return "\n".join(["ID       AGENT     STATUS         TITLE", *map(row, registry.values())])
    if action in ("create", "import"):
        if action == "create":
            spec = {k: v for k, v in vars(args).items() if k in tasks.FIELDS and v is not None}
            if args.read_only:
                spec["scope"] = []
            specs = [spec]
        else:
            specs = args.specs
        return "\n".join(row(tasks.create(registry, repo.root, spec)) for spec in specs)

    task = registry.get(args.id)
    if not task:
        raise KodverkError(f"Unknown task {args.id}")
    if action == "show":
        return json.dumps(task, indent=2)
    if action == "handoff":
        return prompts.handoff(task)
    if action == "prompt":
        return prompts.prompt(task)
    tasks.update(repo, registry, task, args)
    output = row(task)
    if action in ("start", "transfer"):
        output += f"\nWorktree: {task['worktree']}\nNext: kodverk prompt {args.id}"
    if action in ("pause", "transfer", "finish", "checkpoint"):
        output += f"\nHandoff: kodverk handoff {args.id}"
    return output


def main():
    args = parser().parse_args()
    try:
        if args.command == "plan":
            print(prompts.plan(args.goal))
            return 0
        if args.command == "ui":
            signal.signal(signal.SIGTERM, signal.default_int_handler)
            signal.signal(signal.SIGHUP, signal.default_int_handler)
            return server.serve(".", args.port, not args.no_browser)
        repo = Repository()
        if args.command == "init":
            repo.init()
            return 0
        if args.command == "import":
            raw = sys.stdin.read() if args.file == "-" else Path(args.file).read_text(encoding="utf8")
            args.specs = json.loads(raw)
            if not isinstance(args.specs, list) or not args.specs:
                raise KodverkError("Expected a nonempty JSON array of tasks.")
        exclusive = args.command in ("run", "transfer", "cancel", "done")
        guard = repo.run_lock(args.id) if exclusive else nullcontext()
        with guard as lock:
            if args.command == "run":
                with repo.transaction(readonly=True) as registry:
                    task = registry.get(args.id)
                    if not task:
                        raise KodverkError(f"Unknown task {args.id}")
                    prompt = prompts.prompt(task)
                # Hold only the task lock while the client is running.
                return runner.launch(task, prompt, lock, repo.root)
            readonly = args.command in ("list", "show", "prompt", "handoff")
            with repo.transaction(readonly=readonly) as registry:
                output = dispatch(repo, registry, args)
        print(output)
        return 0
    except KeyboardInterrupt:
        # Interrupted before the interactive client took over.
        return 130
    except (KodverkError, OSError, ValueError) as exc:
        print(f"kodverk: {exc}", file=sys.stderr)
        return 1
