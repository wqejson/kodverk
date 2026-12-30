# Kodverk

[![Tests](https://github.com/wqejson/kodverk/actions/workflows/tests.yml/badge.svg)](https://github.com/wqejson/kodverk/actions/workflows/tests.yml)

Describe a goal. A manager splits it into tasks, your Claude Code and Codex
agents do them side by side, and you review and merge. Everything runs on your
computer and uses the plans you already pay for.

![The Board: four tasks on a track, each with the agent that works on it](docs/ui/screens/board.png)

| Check the plan, then start | Review, then merge |
| --- | --- |
| ![The Goal page with a plan of four tasks](docs/ui/screens/goal.png) | ![The Review page with a problem that the other model found](docs/ui/screens/review.png) |

The pictures show made-up data.

- **Two plans, one team.** Codex and Claude work on the same goal. When one plan runs
  out of limit, the other can take over with the files and a note.
- **Each task has its own copy.** Agents work in separate Git worktrees, so they do
  not overwrite each other or your files.
- **A second pair of eyes.** Your checks run on the finished work, and the other plan's
  model reviews it.
- **You decide.** Nothing starts, leaves the sandbox or merges without your yes, and
  Kodverk never pushes.

Kodverk is an independent project. It is not made or endorsed by Anthropic or OpenAI.

## Start

You need:

- macOS or Linux. On Linux you type the project folder's path, and there are no desktop
  notifications. Windows does not work.
- Python 3.9 or newer and Git 2.36 or newer. There is nothing else to install for Kodverk.
- [Claude Code](https://code.claude.com/docs/en/setup) or
  [Codex CLI](https://developers.openai.com/codex/cli), or both, with your own
  subscription. Two plans give you the reviews and the handovers between them.

```sh
git clone https://github.com/wqejson/kodverk.git
cd kodverk
./kodverk ui
```

Your browser opens and walks you through three things, once:

- **Accounts**: a button starts each client's own sign-in in your browser.
  Kodverk never sees your password or keys.
- **Project folder**: choose the project to work in. If it isn't in Git yet,
  Kodverk offers to save a first version of it.
- **Trust**: Kodverk runs nothing in a folder until you say you trust it.

Start it inside a project to skip choosing. Click the project's name at the top
to switch projects, or to sign out of Codex or Claude. Signing out applies to the
whole computer. Keep the terminal window open while agents work. Ctrl-C
stops them and saves their work. Closing the browser tab does not.

1. **Goal**: a conversation with the manager. Describe what you want, choose which
   model plans it, check the plan and press Start. When you have seen the result,
   write what to change. The manager sees the earlier work and picks only the
   agents that change needs. Attach files, drop them on the page or paste a
   screenshot. Earlier goals stay in the list on the left.
   Every task keeps its full log there, also after you close Kodverk: what the
   agent was told, its thinking, commands with their output, and its answers.
2. **Board**: a track with a lane for each task, from writing to the finish line, your
   branch. Watch the agents, read their full logs, stop them or change agents.
3. **Review**: read the changes, then merge or ask for changes. The other plan's model
   has read them first: Claude reads what Codex made, and Codex what Claude made.

Each agent has a small character: a robot for Codex, a fox for Claude, and the
manager wears a cap. It types while it works, waves when it needs you, sleeps
while its plan is out of limit and passes a baton when a task changes hands. Turn
them off with "Show characters" on the Agents page.

**Memory** holds short notes that outlive a goal, such as "no shiny surfaces". The
manager reads them for every goal and puts only what a task needs into that task.
The manager and the agents rarely suggest a note, an agent only once its work is merged.
What you turn down is not suggested again. Nothing is remembered until you press Keep. It holds about one page, so planning
stays cheap. To start, ask the manager to read the project and suggest notes.

Agents, Skills and Usage hold the settings: which model each agent uses, what it
is responsible for, its skills, and when to warn you about a limit. A long skills
library can be searched and narrowed to used, not used or one agent. An agent gets
all its skills with every new task, so take away the ones it does not need.

## Good to know

- Each task runs in its own copy of the project, made from your last commit.
  Uncommitted changes are not in it, so commit first.
- "Merge" is a local `git merge --no-ff` into the branch you started from.
  Kodverk never pushes or fetches, and only you can merge.
- Agents run inside their client's sandbox. When one needs more, such as a browser
  or a missing tool, it asks. You choose Allow once or Don't allow, on every screen,
  and it waits. "Allow all this session" says yes to every agent in the project until
  you close Kodverk or press "Ask me again" on the Board. Those steps run with your own
  access to the computer. Notion changes, sudo, pushing, publishing and deleting folders
  outside /tmp still ask, but a script can hide such a step. A browser that shows only the agent's own page, without a window and
  with a temporary profile, can be allowed for good. Undo that on the Agents page.
- Notion is optional. Connect it under Folder and accounts, once for each client, on
  Notion's own page. The manager can then read it, and so can agents with "Use Notion"
  on. Every change to a page asks you first. Agents can open every page in the chosen
  workspace that you can open.
- The checks do not run in a sandbox. Pressing Start
  approves the check commands shown in the plan, and Kodverk runs them with
  your own access. A check can run code the agent just wrote. A check that needs a
  program you don't have is shown as not run, and the agent is not asked to fix it.
- Work that passes its checks is reviewed by the other plan. The reviewer marks each problem as one that must be fixed or as
  minor, such as a case that hardly ever happens. Minor points alone do not hold up the work: Review still says "Safe to merge",
  lists them, and lets you ask the agent to fix them. If something must be fixed, the
  agent gets one round to fix them and the reviewer looks once more. It only reads: it
  runs nothing, changes nothing and never merges. Without the other plan, the task says it was
  not reviewed. Each review uses some of that plan's limit. Turn reviews off on the Agents page.
- Pictures an agent takes of its result, at most six, are shown on Review and to the reviewer. Kodverk keeps copies outside
  your project.
- A fix never goes round in circles. When a round changes no files, or two rounds leave the same problem, Kodverk stops asking and Review
  says "This one is your call". The reviewer also reads the agent's answer, and may not ask for proof it has no way to get.
- The manager can suggest a new agent when nobody on the team fits, or when you ask for Claude or Codex and no
  fitting agent runs on it. You see its job and model in the plan, and can change what it runs on or refuse it.
  It is added only when you press Start.
- The manager knows what each agent runs on, how much limit is left, and how the agent's earlier tasks went. When its
  own limit runs out, the other plan's default model plans instead. Your choice of manager stays as it is.
- Review says "Safe to merge", "Fix this first", "This one is your call", "Not reviewed" or "Not fully checked", with the reason. It means that the checks
  passed and the other model found nothing that must be fixed. It is advice, and you still decide.
- When the connection drops, agents, reviews and planning try again by themselves. An agent waits 10 seconds at first and
  up to 5 minutes later, then goes on in its own conversation. After five tries without progress it stops and tells you.
- If an agent shows no step for 10 minutes, the page says so. It is never stopped for that, because a build can take long.
- An agent keeps one conversation per task. A fix, a change you ask for or "Continue" goes on in
  it, so the agent does not read everything again. It starts over when that is cheaper (a long
  conversation that is over an hour old), or when the agent, its model, job or skills changed.
- Each finished task and each plan shows the tokens it used, as the client counted them. "From the cache" is text
  the client had read shortly before. A run that was stopped can miss some of what it wrote.
- A task's copy gets the `node_modules` folders that are installed in your project. They are
  copies, so nothing an agent installs reaches yours.
- When a plan runs out of limit, the task moves to the agent's backup with its
  files and a note. Kodverk never switches to an API key.
- Projects from when this app was called AgentRelay open as they are. Their settings stay in `.git/agentrelay` and
  `~/.agentrelay`, and their finished tasks keep their AR numbers and `agentrelay/` branches. New tasks get KV numbers.
- The page answers only on this computer, at the address printed at launch.
- `./kodverk ui --port 5000` picks another port. `--no-browser` only prints the address.

## Privacy and limits

- Kodverk has no server and sends no statistics. Your code goes only where Claude Code and
  Codex send it. Notion and importing a skill from GitHub are contacted when you use them.
- Goals, settings and logs stay in the project's `.git/kodverk` folder and in `~/.kodverk`. A log
  can contain what a command printed, so read it before you share it.
- **Kodverk's Codex chats appear in your own Codex history.** Codex files them like chats from
  its editor extension.
- The sandbox belongs to the clients. Checks, and every step you allow, run with your own access
  to the computer. Use Kodverk on projects you trust.
- Agents use your plans' limits, and a review costs some extra. Your plans' terms apply.
- This is an early version, made and used by one person. Commit your work before you start a goal.

## Command line

Everything also works without the page, for example to hand a half-finished task from one client
to the other by hand. See [docs/command-line.md](docs/command-line.md).

## Development

Run `python3 -m unittest discover -s tests -v`. The tests use temporary Git
repositories and stand-in clients, and require no provider login. Optional packaging via
`python3 -m pip install .` provides the same `kodverk` command.

The page's source is in `ui/` and its built files are committed in `src/kodverk/web/`,
so running Kodverk needs no Node. After a change, run `npm ci`
and `npm run build` in `ui/`.

`PROJECT.md` explains the parts, and `DECISIONS.md` why they are the way they are.

## Licence

[MIT](LICENSE). The parts by others that the page contains are listed with their licences in
[THIRD-PARTY-LICENSES.txt](src/kodverk/web/THIRD-PARTY-LICENSES.txt).
