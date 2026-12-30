# Kodverk

Kodverk is a local web page, `kodverk ui`, that plans a goal, runs Claude Code and
Codex agents in parallel, and merges what the person approves. The engine under it
also works from the command line: the maintainer
runs `kodverk prompt ID` for a manual handoff or `kodverk run ID` to open Claude Code
or Codex interactively in a task worktree. Provider login remains in the client.

## Entry points

- `./kodverk` calls `src/kodverk/cli.py`. `./relay`, the command's old name, still works.
- `repository.py` manages Git, worktree snapshots and the shared JSON registry.
- `tasks.py` owns lifecycle transitions, validation and scope checks.
- `prompts.py` formats planning prompts, worker prompts and handoffs.
- `runner.py` checks subscription status and launches the assigned CLI without a shell.
- `home.py` handles accounts, choosing a folder and trust, before a project is open.
- `engine.py` plans, schedules, checks, hands over and merges tasks for the page.
- `workers.py` runs a client without a terminal and turns its output into one log format.
- `files.py` keeps what the person attaches to a message.
- `store.py` keeps agents, skills, settings and logs. `server.py` serves the page.
- `ui/` is the page's source (React, Tailwind, beUI). `src/kodverk/web/` is its build.
  Follow `.agents/skills/kodverk-ui/SKILL.md` for any change to it.

## Verification

Use Python 3.9+ on macOS or Linux and Git 2.36+. Run
`python3 -m unittest discover -s tests -v` from the checkout root.
After a change in `ui/`, run `npm run build` there and commit the build.
Tests create disposable repositories. Avoid using the live task queue for fixtures.
