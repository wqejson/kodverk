# Good to know

Short answers. Jump to what you need.

[Merging](#merging) · [Permissions](#permissions) · [Reviews](#reviews) · [Limits](#limits) · [Memory](#memory) · [Notion](#notion) · [Your data](#your-data) · [Linux](#linux) · [Work on Kodverk](#work-on-kodverk)

## Merging

- A merge stays on your computer. It is a local `git merge --no-ff` into the branch you started from.
- Not happy? Press **Ask for changes**. The agent goes on where it stopped.

## Permissions

- **Allow once** says yes to one step.
- **Allow all this session** says yes to every agent until you close Kodverk. Pushing, publishing, `sudo`, Notion changes and deleting folders outside `/tmp` still ask. A script can hide such a step.
- Every step you allow runs with your own access to the computer.
- Pressing **Start** also approves the checks listed in the plan. They run outside the sandbox.

## Reviews

| It says | It means |
| --- | --- |
| Safe to merge | Checks passed, and the other AI found nothing that must be fixed. |
| Fix this first | A check failed, or something must be fixed. One press sends it back to the agent. |
| This one is your call | Another round would not help. You decide. |
| Not reviewed / Not fully checked | Something could not run. Look yourself. |

It is advice. You always decide. You can turn reviews off on the Agents page.

## Limits

- Is one plan out of limit? The task moves to the agent's backup, with its files and a note.
- Kodverk never switches to a paid API key.
- The Usage page can warn you at any percentage.

## Memory

- Short notes that every new goal starts with, such as "no shiny surfaces".
- Nothing is remembered until you press **Keep**.

## Notion

- Optional. Connect it under **Folder and accounts**.
- Agents can then open every page in that workspace that you can open. They ask before they change one.

## Your data

- Goals, settings and logs are in your project's `.git/kodverk` folder and in `~/.kodverk`.
- A log can contain what a command printed. Read it before you share it.
- Kodverk never sees your passwords. Claude Code and Codex sign in by themselves.

## Linux

- Type the project folder's path. The folder window and desktop notifications are Mac only.
- Windows does not work.

## Work on Kodverk

```sh
python3 -m unittest discover -s tests   # the tests, no sign-in needed
cd ui && npm ci && npm run build        # only after you change the page
```

| Folder | What is in it |
| --- | --- |
| `src/kodverk` | The app, in Python without other packages |
| `ui` | The page's source (React). Its build is committed in `src/kodverk/web` |
| `tests` | Tests with stand-ins for Claude Code and Codex |
