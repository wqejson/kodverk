# Decisions

## 2026-12-22 · Local coordination

- Humans assign tasks and choose when to launch an interactive worker. The CLI
  does not manage credentials, observe quotas or execute verification strings.
  `kodverk ui` does the last two, see below.
- Keep a single JSON registry in Git's common directory. All linked checkouts
  see the same reservations. A file lock spans conflict detection and updates.
  Atomic replacement keeps an incomplete JSON write out of the live registry.
- Render Markdown from structured checkpoints and Git snapshots on demand.
  This avoids maintaining a second copy of task history.
- Reserve literal paths during work, pause and review. Transfer ownership in
  the same worktree to preserve uncommitted edits. Only a human accepts work.

## 2026-12-22 · Linked worktree sandbox checks on macOS

The fixture was a disposable linked checkout with its Git common directory
in a separate sibling tree, outside the checkout's writable root. Git was
2.39.5 (Apple Git-154). No production branch or task was used.

| Client and mode | File in checkout | File in Git common directory | Empty commit |
| --- | --- | --- | --- |
| Codex CLI 0.174.0-alpha.17, `codex sandbox -c 'sandbox_mode="workspace-write"'` | Allowed | Denied, errno 1 | Denied, exit 128 creating the linked index.lock |
| Claude Code 2.1.354, sandbox enabled with unsandboxed fallback disabled | Unverified | Unverified | Unverified |
| Same fixture, ordinary shell outside the sandbox | Allowed | Allowed | Succeeded, exit 0 |

Claude Code's bundled executable reported no CLI login. Interactive startup
stopped at subscription sign-in before the shell was available. This is not
evidence of either a permission grant or a denial. Desktop sign-in alone did
not establish a CLI session in this test.

To repeat, use a disposable linked worktree with a configured Git author.
Inside the client's sandbox, independently try a temporary file in the working
directory, a temporary file under the output of
`git rev-parse --path-format=absolute --git-common-dir`, and
`git commit --allow-empty -m "sandbox probe"`. Check each exit code. Run
the same commands without sandboxing only as a control in the disposable repo.

Run registry updates and commits from a terminal with Git metadata access
when a worker lacks it. Read-only prompt and handoff commands use a shared
read lock. A normal terminal's success does not establish sandbox permissions.

## 2026-12-22 · Interactive client launch

`kodverk run ID` requires an active assignment and recognized subscription login.
It checks the selected executable in the task worktree with the same filtered
environment used for launch. Codex uses the OpenAI provider, a fresh process
and forced ChatGPT login. Claude Code loads normal settings during the login
check and launch so project guidance, permissions and hooks apply. Kodverk checks
`authMethod` and `apiKeySource` to refuse helpers and settings keys. Unknown authentication
results stop the launch. The prompt is one literal argument. The registry
lock is released before the interactive session so handoffs remain available.
The operator stops the old worker before transferring ownership.

## 2026-12-22 · The local app, `kodverk ui`

- **Python standard library at run time.** The page is built ahead and committed,
  so using Kodverk needs no Node.
- **Kodverk commits, not the worker.** A sandboxed worker cannot write to the shared
  Git directory, and must not: Git runs programs named in its settings. Kodverk also
  restores a worktree's `.git` file if a worker changed it.
- **Kodverk runs the checks**, outside the sandbox, and only the exact commands that
  were on screen when the person pressed Start. A program missing on this computer
  (exit code 127) is not the agent's fault: no retry, but merging still needs a yes.
- **Only the person merges.** Local `git merge --no-ff`, never a push or a fetch.
  A newer base branch is merged into the task first and the checks run again.
  Uncommitted edits block a merge only when it would touch the same files.
- **No full-access modes. Leaving the sandbox takes the person's yes.** Codex runs
  through `codex app-server` with `workspace-write` and approval `on-request`,
  because `codex exec` cannot ask. Claude Code runs with `acceptEdits` in its own
  sandbox and `--permission-prompt-tool stdio`, which sends each question to Kodverk.
  Read-only runs and the manager cannot ask. "Always allow" is narrow on purpose:
  one browser command whose every option is on a short list (`asking.py`). A browser
  cannot start inside either sandbox, so without this no agent could see its page.
  "Reach package sites" opens the network for Codex,
  and a fixed list of package sites for Claude Code, whose sandbox needs names.
- **Notion goes through its official MCP server and the clients' own sign-in**
  (`notion.py`). The server is passed as options of each run, so the person's Claude
  Code and Codex settings stay as they are, and agents without Notion pay nothing for
  it. Reading tools are on a fixed list. Everything else asks, once per call. The
  claude.ai Notion connector is off in Kodverk's runs, because it can open other
  workspaces. The manager only gets the reading tools.
- **The parent holds the run lock.** Kodverk stays alive while a client runs. Passing
  the lock to the client lost it with npm-installed Codex.
- **Limits and models come from the clients** and using them costs no plan usage:
  Codex `app-server` (`model/list`, `account/rateLimits/read`), and Claude Code
  control requests (`initialize`, `get_usage`, which is marked experimental).
  Usage per agent is an estimate, because a limit belongs to the whole plan.

### What has run against the real clients

Tried on 2026-12-22 on macOS with Python 3.9.6, Git 2.39.5, both clients signed in
with subscriptions, in a throwaway project. Claude Code planned two small tasks,
each client did one, and both were checked and merged.

| | Codex CLI 0.179.0 | Claude Code 2.1.355 |
| --- | --- | --- |
| Plan, edit, sandboxed commands | Edit and commands | Plan, edit and commands |
| Model list and both limits | Yes | Yes |
| Thinking | A short heading at high effort. None at low effort. | A readable summary at high effort. None on easy tasks. |
| Running out of limit | Stand-in only | Stand-in only |

- Clients think as much as their effort setting allows, so each agent has a
  Thinking setting. Empty means the client's own configuration.
- Claude Code reports live limits under `rate_limit_info.unifiedWindows`, as
  fractions. The top-level `utilization` can be missing.
- Everything else was tested with the stand-in clients in `tests/fake_client.py`.

## 2026-12-22 · Accounts, folders and trust

- **The clients sign themselves in.** The buttons start `claude auth login --claudeai`
  and `codex login`, which open the browser and keep their own credentials. Their
  output holds a one-time address, so Kodverk discards it.
- Signing out runs `claude auth logout` or `codex logout`, which sign the client out
  on the whole computer. It is refused while that client is working.
- **Trust is Kodverk's own gate.** `claude -p` and `codex exec` never ask whether a
  folder is trusted, yet a repository's hooks and tool servers can run programs
  (https://code.claude.com/docs/en/permissions). So Kodverk starts no client in a
  folder, and creates nothing in it, before the person trusts that exact project.
  Account checks run in `~/.kodverk`, never in the chosen folder.
- For a trusted project, Codex gets `trust_level="trusted"` for that run only.
  Kodverk does not edit `~/.codex/config.toml` or `~/.claude.json`. Claude Code
  therefore still ignores `permissions.allow` rules in a project's own settings.
- `~/.kodverk/home.json` lists trusted and recent folders. One project is open
  at a time, and switching waits until no agent is working.
- A folder without commits gets a first version only when asked. Files that usually
  hold secrets go in `.git/info/exclude` first.

## 2026-12-22 · Goals are conversations

- `app.json` keeps every goal as a list of messages under `goals`. Each message holds
  the manager's reply and the plan it led to, and each started draft names its task.
  The single `goal` from earlier versions becomes the first message of a goal.
- A follow-up is planned from the last ten messages with each task's agent, files,
  state and short summary, not from logs or diffs. That keeps small changes cheap.
  The manager is told to plan only the change, usually as one task for one agent.
- A message about a plan that has not started replaces that plan. A question gets an
  answer and leaves the plan alone.
- A new goal no longer cancels unfinished tasks. "Discard" drops one task, keeps its
  branch, and stops the tasks that waited for it until the person continues them.

## 2026-12-22 · Attached files

- Files on a message are copied to `.git/kodverk/files/<id>/`, never into the
  project, so they cannot end up in a commit by accident. An agent copies one in only
  when its task needs it. Files that were never sent are removed after two days.
- The manager sees every file on the new message and says which task needs which.
  An agent gets only those, by path. Codex also gets images with `-i`, placed before
  other options because it takes every value that follows.
- The page shows only plain images. Anything else downloads, because an attached web
  page would otherwise run on Kodverk's own address.

## 2026-12-22 · Logs are kept with the goal

- Logs were always saved in `.git/kodverk/events/`, but the page could only reach
  them through the open goal. Each task now has its own log on the Goal page, and each
  message has the manager's planning log (`plan-<goal>-<message>.jsonl`).
- A log also holds the exact prompt and up to 8,000 characters of each command's
  output, the end first. Files are private to the person (mode 600) and stay out of
  Git. An output can contain a secret that a command printed, so never share a log
  without reading it.

## 2026-12-22 · Characters

- **They repeat what the words say.** A pose always follows from state the engine
  reported, the same state is written next to it, and screen readers skip it.
- They are one picture, `ui/src/pixels.png`, drawn by `ui/pixels/draw.py` with only
  the Python standard library. Playing it calls no model and uses no limits.
- What an agent wears follows from its name and job, so there is no setting to keep.
  Agents on the same plan differ while there are looks left.
- "Show characters" is remembered in the browser, like dark mode. With reduced motion
  they stand still. When off, agents have their letter again.
- The drawing advice came from Pixel Art Studio
  (github.com/MingfengHong/pixel-art-studio, MIT). None of its code or art is used.

## 2026-12-23 · Agents that stop too early

Two World Agent tasks in the game ended after seconds with "Remaining: …", without
an error or a permission request. The prompt asked agents to "ask rarely" and
to stop when they could not finish. It now says that permission requests are
expected and names the only reasons to stop early.

When a run still ends with a "Remaining:" line, Kodverk sends one more
message in the same conversation, at most twice, and not again if the last one
led to no new step. The same conversation keeps what the agent already read.
Tasks without files are not pushed on, because their sandbox is read-only. The
manager is told to give a task that runs programs or measures a file for its results.

A merge with failed checks lists what is missing. The button that keeps things
as they are takes the place of the one just clicked, so a double click is safe.

## 2026-12-23 · Project memory

Goals knew nothing of each other. Each project now has up to 3,000 characters of
short notes, which the manager gets for every goal. Agents do not see them. The
manager repeats a note in the task that needs it, so agents' prompts stay small.

- Suggestions cost no extra run. The plan has a `remember` list, and an agent may
  end with up to two "Remember:" lines, shown after its work is merged.
- Nothing is remembered without the person. A note reaches every later plan, and an
  agent may have read it on a web page.
- Notes are in `.git/kodverk/app.json`, not in a project file, so keeping one
  never leaves uncommitted changes that block a merge. Rules for everyone belong in
  AGENTS.md. Whole conversations are not kept in the memory.

## 2026-12-23 · Allow all this session

Some people work by describing results and do not want to read each request.
One press now answers yes for every agent of the project, also to requests that
already wait. This loosens "Leaving the sandbox takes the person's yes" when the person chooses it.

- It lives in memory only. Closing Kodverk or switching projects ends it, so a
  forgotten yes never outlives the session. The Board says when it is on.
- The clients keep their sandbox and still send each request, so every allowed step is in the log.
- `asking.grave` keeps a few steps that cannot be undone, such as sudo, a push or a
  deleted folder. It reads words, so it prevents accidents and is not a barrier.

## 2026-12-29 · Results you can trust

The person was the only reviewer, and a task with a failed check still said "Ready for
you to review". Finished work is now read by a model of the other plan, because a
model finds its own mistakes less easily, and both plans are there anyway.

- The reviewer gets the task, the change and the check results in its prompt, in a
  read-only run with a fixed answer format. It is told to leave out style and guesses.
- One round of fixes and at most two reviews per run, so two models cannot argue on the person's limit.
  Work with a failed check is not reviewed, because it needs the person already.
- A review only adds information. If it is out of limit, stopped or unreadable, the task still
  reaches the person and says that it was not reviewed. Problems never block a merge.
- Copies get the installed `node_modules`, cloned where the disk can. A link would let an agent's
  checks change the person's own packages. Other ignored files, such as `.env`, stay out.

## 2026-12-29 · Less wasted limit

Each fix round began a new conversation: the whole prompt with all skills, and an agent
that read the same files again.

- A task keeps the ID of its agent's conversation. Claude Code continues it with `--resume`, Codex with
  `thread/resume`. If the client no longer has it, the task goes out in full, once.
- Continuing reads the whole conversation again. That is cheap for about an hour, while the client has it in its
  cache. After that, only conversations under 50,000 tokens are continued.
- An agent without the conversation, such as a backup after a limit, gets up to 3,000 characters of the
  last things said, thought and run. No model is asked to write a handover, because the limit is gone by then.
- Token counts come from the clients. Claude Code reports each turn, Codex the whole conversation, so
  Codex's earlier runs are subtracted. They are numbers to compare changes with, not a bill.
- Read-only tasks for Codex still start over. They run once with `codex exec`.

## 2026-12-29 · A manager that knows the team

In a real try, a project with one agent got every task given to it, and an agent made by hand ran on the wrong plan unnoticed.

- Suggested agents live in the plan, not in the team. Start approves them like it approves checks: the page sends
  what it showed, and anything else is refused.
- The manager returns which client the person asked for, task by task. The page compares it with the chosen agent itself,
  so the warning also appears when the person changes the agent later.
- An agent's record is counted from its tasks: merged, discarded, sent back, problems in review. No model rates agents.
- Out of limit while planning means one try with the other plan's default model.
- The advice on Review is worked out from checks, review and open points. No model writes it.

## 2026-12-29 · Lost connections and long logs

- Both clients say why a turn failed: Claude Code with `terminal_reason` and the error's kind, Codex with `codexErrorInfo`.
  Only connection and server errors are tried again. A refusal, a limit or a crash still stops at once.
- An open log fetches only its new steps and draws the last 300. Before, an open log of 2,000 steps
  downloaded 38 MB in 8 seconds. Now it downloads next to nothing after the first load.
- The live state no longer carries the text of every skill, and the branch is read from `.git/HEAD`.

## 2026-12-29 · Reviews tell "must fix" from "minor"

In a real try the reviewer sent an expense report back twice over sums of numbers far beyond any real expense.

- The reviewer marks each problem as "must" or "minor". Only "must" sends work back, says "Fix this first" and counts in the agent's record.
- A missing or odd weight counts as "must", so a bad answer or an older review never makes work look better than it is.

## 2026-12-29 · The race track look

The person asked for ideas for a better look and picked "Race track" out of three.

- The Board shows where a task is, not when it will be done. The time chart drew an estimate that no engine state backed.
- A lane is a task. An agent with two tasks has two lanes, and a handover changes the runner inside the lane.
- The colours are Harbour: neutral greys, one muted teal band with the decision, and yellow only for what waits for the
  person. The person found the first dark green too heavy and asked for something calmer and more professional.
  The main colour is teal because blue and orange already mean the two plans.
- Review opens with the verdict and shows each problem at its line. The reviewer is now asked for the line number;
  without one the problem stands above the changes.
- The heading font, Sofia Sans Extra Condensed (OFL), is bundled like the others. The old mockup file was removed, it is in Git's history.

## 2026-12-29 · The Goal page stays a chat

The race track look first gave the Goal page a big title, a full-width plan and hid earlier goals behind a button.
The person found that more confusing than the chat before. The chat, its message bubbles and the list of goals on
the left are back, in the new colours. The new-goal screen is again one question and one box.

- One box in the newest round says what is next and holds the only yellow button. Before, each row had its own button.
- The commands that Start approves are listed in that box, so nobody approves what they have not seen.
- Files and instructions of a task are under "Details". Earlier rounds that are fully merged fold to one line.

## 2026-12-29 · Fewer suggestions, and a skills list to search

In real use on a game, twelve suggested notes piled up. All were technical details of the engine or of one file, two
were about the same files, and the person found them useless.

- An agent may suggest one note, and only a wish of the person or a step without which work on the project fails, in
  words that someone who does not read code understands. The manager may suggest one, or ten when asked for notes.
- A suggestion is skipped when it nearly repeats a note, another suggestion or one the person turned down. Agents word
  the same thing differently, so two notes that name the same path or setting and share four longer words count as one.
- The Memory page shows the three newest first and can drop all of them after a second press. The app never drops them for the person,
  except that only the twelve newest are kept, as before.
- Skills can be searched and shown as used, not used or of one agent. "Used" means that an agent has it, not that a task needed it.
  Libraries of up to eight skills show no filters. An agent's own page lists its skills and adds others by search.
- An agent without a task says "no task". "Free" read like a price beside the name of a plan.

## 2026-12-29 · AgentRelay is now Kodverk

- Data saved under the old name is used where it is: `~/.agentrelay`, `.git/agentrelay` and `.agentrelay/config.json`.
  Only what does not exist yet gets the new name. Moving it would break a running older version, a rollback, and the
  Notion sign-in, which Claude Code ties to the folder's path. Both versions also share one lock this way, so they
  cannot work on the same project at once.
- Task numbers go on: after AR-029 comes KV-030. Old branches, worktrees and commits are not renamed.
- In saved logs, `by: "relay"` still marks a step the app did itself.
- The package moved to `src/kodverk`, because the command `kodverk` takes that name in the checkout.
- `./relay` stays as a pointer to the new command.
- The logo is a K in the squares of the pixel characters: the trunk is your branch, the blue and orange arms are Codex and Claude.

## 2026-12-30 · A review that nobody can satisfy ends with the person

In the car game a task asked for pictures. The agent took them, but the reviewer gets only the code change, so it said three more times
that they were missing. The agent changed nothing in those rounds and said why, and the reviewer never got to read that.

- Agents save pictures in one folder under /tmp. Kodverk copies them, gives them to the reviewer and shows them on Review.
- The reviewer reads the agent's answer to its last points. Missing proof is never a problem, because the agent cannot send any.
- Whatever the subject is: when a round changes no files, or the same must-fix problem is left after two rounds, the button that asks for the same thing
  goes away and the person decides. Work that did not change is not read again after a request from the person.
- "Remaining:" alone no longer offers a fix. Kodverk has already told that agent to continue, up to twice, before it says so.
- Problems stand at the top of Review, with a link to their line. One that is not about a line says so.
