<div align="center">

<img src="src/kodverk/web/kodverk.svg" width="72" alt="">

# Kodverk

**One goal. Claude Code and Codex build it side by side. You merge.**

[![Tests](https://github.com/wqejson/kodverk/actions/workflows/tests.yml/badge.svg)](https://github.com/wqejson/kodverk/actions/workflows/tests.yml)

![A goal becomes a plan, agents work on it side by side, and the finished work is merged](docs/images/demo.gif)

<sub>The real app, with made-up data.</sub>

</div>

**Why?** I made Kodverk for fun, to help me build my own projects. I wanted Claude Code and Codex to work together on two $20 plans, instead of paying for a $100 one 😂

## Start

```sh
git clone https://github.com/wqejson/kodverk.git
cd kodverk
./kodverk ui
```

Your browser opens and shows you the rest.

**You need:** macOS or Linux, Python 3.9+, Git 2.36+, and
[Claude Code](https://code.claude.com/docs/en/setup) or
[Codex](https://developers.openai.com/codex/cli) with your own plan. Both is best.

## How it works

| 1. Say what you want | 2. Watch them work | 3. Merge |
| :---: | :---: | :---: |
| ![Goal page](docs/images/goal.png) | ![Board page](docs/images/board.png) | ![Review page](docs/images/review.png) |
| A manager splits it into tasks. | Each agent has its own copy of your project. | With both plans, the other AI checks the work first. |

## Meet the team

| <img src="docs/images/codex.gif" width="72" alt="Robot at a laptop"> | <img src="docs/images/claude.gif" width="72" alt="Fox at a laptop"> | <img src="docs/images/manager.gif" width="72" alt="Fox with a cap and a clipboard"> | <img src="docs/images/needs-you.gif" width="72" alt="Robot with an exclamation mark"> | <img src="docs/images/handover.gif" width="72" alt="Fox with a baton"> | <img src="docs/images/sleeping.gif" width="72" alt="Sleeping fox"> |
| :---: | :---: | :---: | :---: | :---: | :---: |
| **Codex** | **Claude** | **Manager** | Needs you | Takes over | Out of limit |

## You stay in charge

- ✋ Nothing starts or merges without you.
- 🔒 Agents ask before they leave their sandbox.
- 💻 It runs on your computer. No Kodverk server, no tracking.
- 🚫 It never pushes to GitHub.

## Before you start

- **Commit your work first.** Agents start from your last commit.
- **It uses your plans' limits.** Reviews use some too.
- **Codex chats from Kodverk show up in your Codex history.**
- **Only use it on projects you trust.** Checks run with your own access.

## More

[Good to know](docs/good-to-know.md) · [Command line](docs/command-line.md) · [MIT licence](LICENSE) · [Licences of others](src/kodverk/web/THIRD-PARTY-LICENSES.txt)

<sub>An early, independent project. Not made or endorsed by Anthropic or OpenAI.</sub>
