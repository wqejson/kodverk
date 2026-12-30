# Command line

The commands under the page. You do not need them to use it.

Coordinate interactive sessions by hand. These commands never call a model,
execute verification strings or merge.
From the Kodverk checkout, run `./kodverk --help`. To use this copy in another
project, add the checkout to your current shell's search path.

```sh
export PATH="$PWD:$PATH"
cd /path/to/your/project
kodverk init
```

Run initialization inside an existing non-bare Git repository. It creates
missing `AGENTS.md`, `PROJECT.md`, `DECISIONS.md` and `.kodverk/config.json`
in the primary checkout. It preserves existing files. Reconcile any existing
Claude instructions with the shared rules. Review and commit the guidance you
want workers to see. New worktrees start from the primary checkout's committed
HEAD. Uncommitted edits and ignored local settings stay in their original checkout.

## Give an agent a task

```sh
kodverk create "Validate login input" \
  --goal "Reject malformed email without changing successful login" \
  --scope src/auth/validation.ts tests/auth/validation.test.ts \
  --context src/auth/login.ts --acceptance "Malformed email returns 400" \
  --verify "npm test -- auth"
kodverk assign KV-001 claude
kodverk list
kodverk start KV-001
kodverk prompt KV-001
```

Use the ID printed by `create`. Review the prompt before sending it to a worker,
especially for imported tasks. In a terminal with the assigned CLI on PATH, run

```sh
kodverk run KV-001
```

This opens the interactive client in the task worktree and passes the prompt
as a single argument. The task must already be in progress. Exiting the client
leaves it in progress. While the client runs, a per-task lock blocks a second
`run`, `transfer`, `cancel` or `done`. Checkpoints and other tasks remain available.
The operating system releases the lock on exit or crash. You can also open
the worktree in a desktop client and paste the output of `kodverk prompt KV-001`.
On macOS, `kodverk prompt KV-001 | pbcopy` copies it to the clipboard.

## Subscription login for kodverk run

- For Codex, use `codex login` with ChatGPT. Confirm `codex login status` reports
  a ChatGPT login. Use a current CLI with `--no-daemon` support.
- For Claude Code, use `claude auth login` with your Claude subscription. Check
  `claude auth status --json` for a first-party claude.ai subscription. A desktop
  installation may not put `claude` on PATH or sign the CLI in.
- Kodverk strips inherited provider overrides from both child processes. Claude
  Code loads its normal settings, including `CLAUDE.md`, permission rules and
  hooks. Kodverk refuses to launch when auth status reports an API key helper
  or a key from settings. Codex uses the OpenAI provider and ChatGPT login.
  If login status fails or is unrecognized, the worker does not launch.
- The client consumes its own plan usage. Quotas and optional usage credits
  remain controlled by the provider. Do not include secrets in task prompts,
  which may be visible in the local process list.
- Run coordination commands in a terminal with access to the shared Git
  directory. A sandboxed worker can return a report if Git metadata is read-only.

Use `--agent codex` or `--agent claude` at creation to skip assignment. Repeat
`--context`, `--acceptance` or `--verify` for multiple entries. Use `--read-only`
instead of `--scope` for a review with no permitted edits.

## Switch when a quota runs out

Save progress when practical. A checkpoint is optional.

```sh
kodverk checkpoint KV-001 --summary "Added the validator" \
  --tests "Unit tests passed" --remaining "Check HTTP response"
kodverk handoff KV-001
```

**Stop the previous worker first**, including any running commands that write
files. Transfer changes the recorded owner immediately and keeps the same
branch, worktree, index and untracked files.

```sh
kodverk transfer KV-001 codex
kodverk prompt KV-001
```

Run `kodverk run KV-001` or open the same directory in Codex. If there was no checkpoint, Git supplies
changed paths and commit references. The new prompt marks unknown results
explicitly. Inspect the diff and rerun uncertain checks. Use `kodverk pause KV-001`
to reserve files while idle and `kodverk start KV-001` to resume the same worker.
During a rebase, on a detached HEAD or on an unexpected branch, recovery commands
record the actual state and warn in the prompt. Resolve the operation and return
to the expected branch before submission or acceptance.

## Review and accept

Review the proposed commands before running them. Record the actual outcomes.
Commit the intended edits on the task branch before submitting. Both `finish`
and `done` reject staged, unstaged or non-ignored untracked changes. For a
deliberately uncommitted handoff pass `--allow-dirty` separately to each command.
Scope checks and the check for changes since review still apply.

```sh
kodverk finish KV-001 --summary "Validated email at login" \
  --tests "npm test -- auth passed" --remaining "None"
kodverk handoff KV-001
kodverk show KV-001
```

Inspect the task branch and any outstanding worktree changes. To request
changes, use `kodverk start KV-001` again. Once satisfied, integrate the branch
using your usual Git workflow and run `kodverk done KV-001` before removing the
task worktree. Acceptance checks for edits since submission and releases the
reservation. It does not commit, merge, delete or clean up files. Uncommitted
work is never included in a branch merge.

## Plan several tasks

1. Run `kodverk plan "Add password reset"` and paste the result into either client.
2. Review the returned JSON array and save it as a local file outside your project.
3. Run `kodverk import /path/to/tasks.json` or pipe JSON to `kodverk import -`.
4. Check `kodverk list` and start independent tasks. Start dependent tasks after
   integrating their prerequisites into the primary checkout.

An import succeeds as a whole or leaves the queue unchanged. Scope is required.
An empty array of paths means read-only. Agent, goal, context, acceptance and
verification are optional. Agents can propose tasks but cannot set their IDs,
status, branch or worktree through import.

```json
[
  {
    "title": "Document the login contract",
    "agent": "codex",
    "scope": ["docs/login.md"],
    "context": ["src/auth/login.ts"],
    "acceptance": ["Include successful and rejected requests"],
    "verify": ["git diff --check"]
  }
]
```

## Coordination rules

- `open → assigned → in_progress → review → done`. Active, paused and review
  tasks reserve paths. `kodverk cancel ID` releases them and keeps the worktree.
  Use it only after the worker stops.
- Use literal repository-relative files and directory prefixes such as `src/auth/`.
  A scope of `lib` covers `lib/file` even if the directory is created later.
  No globs, traversal or
  symlink scopes. Claims are compared conservatively across case and Unicode
  variants. `src/api/` and `src/api-v2/` are independent.
- `kodverk extend ID path ...` adds scope after a conflict check. Only extend after
  reviewing why the change is needed. Finish rejects out-of-scope tracked and
  non-ignored untracked changes, including both sides of a rename.
- For a named base branch, Kodverk compares work against its current merge base
  with the task. When the local base is behind its configured upstream,
  Kodverk uses the last fetched upstream for that comparison. It does not fetch
  or move either branch. Diverged bases keep the local comparison.
  Run `finish` before integrating. If the task HEAD moved and the
  base already contains it, Kodverk refuses an ambiguous empty comparison.
  Acceptance reuses the reviewed base. Tasks created before this
  feature or started from detached HEAD use the recorded starting commit.
- If the recorded branch was deleted or renamed, add `--base trunk` to
  `kodverk finish` with the replacement local branch. It must contain the
  starting commit and cannot be the task branch. Kodverk saves the replacement
  only after the submission passes the normal checks.
- Reservations coordinate cooperating sessions. They cannot stop an editor,
  detect incompatible changes in different files, or isolate shared ports,
  databases, nested submodule contents or ignored build outputs.
- The shared local registry is `<git-common-dir>/kodverk/tasks.json`.
  Use `kodverk list --json` for a portable inspection copy and `kodverk show ID` for
  full history. `kodverk handoff ID` renders the latest report as Markdown.
  Back up the registry separately if needed. It does not travel with a clone.
- Default checkout location is `../<project>-worktrees/<ID>/<project>`.
  Set `worktree_parent` in the primary checkout's config or override it with
  `KODVERK_WORKTREE_PARENT`. Relative paths resolve from the main checkout.
  Keep worktrees outside it. Use one clone on a local filesystem with file locking.
- Retry an interrupted checkout with `kodverk start ID`. Kodverk reconnects to a
  matching registered attempt, or uses a fresh numbered branch and path when
  it finds conflicting leftovers. Check `git worktree list` for any earlier
  drafts. Kodverk never deletes or resets these leftovers.
