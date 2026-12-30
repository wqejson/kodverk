---
name: kodverk-ui
description: Design, build and review the Kodverk web UI. Use for any change to its screens, components, wording, colours or accessibility.
---

# Kodverk UI

Kodverk is a local web page where one person hands work to Claude and GPT (Codex) agents and watches it move. That person knows their project, but is no UI expert and does not want to learn a command line. Every screen must answer at a glance: what is happening, who is doing it, and what needs me?

The approved look is "Race track", picked on 2026-12-29 with the Harbour colours. Pictures of the real page with sample data are in `docs/ui/screens/`. Match them, and do not invent a new style.

## The one bold idea

The Board is a running track. Each task has a lane, and its agent runs through Writing, Checks, Second look and Your review to the finish line, which is the project's branch. The place on the track comes only from the state the engine reports (`place` in `words.ts`). It is never an estimate, and nothing predicts how long is left. When a task changes hands, its bar changes colour where the next agent took over. A yellow label marks work that needs the person. Selecting a lane opens that task below, beside the live logs of the working agents.

The same teal band carries the one decision on the other screens: the verdict on Review, the limits on Usage. Keep everything around it quiet. One screen has one teal band.

## Components

The page is in `ui/`: React, Tailwind and beUI (https://beui.dev, source at github.com/starc007/ui-components, MIT). beUI's drawer, switch, checkbox and button are copied into `ui/src/beui/` with their licence. Read a component before adding it, and take one from beUI before writing your own.

| Part of the page | File |
| --- | --- |
| Header, screen menu, connection state | `main.tsx` |
| Shared parts: page heading, steps in a log, dialog, agent choice, notices | `parts.tsx` |
| Track and its lanes | `track.tsx` |
| Permission requests | `asks.tsx` |
| Screens | `goal.tsx`, `board.tsx`, `review.tsx`, `agents.tsx`, `skills.tsx`, `memory.tsx`, `usage.tsx` |
| Project menu in the header | `projects.tsx` |
| Attaching, dropping and pasting files | `files.tsx` |
| Accounts, folder and trust | `setup.tsx` |
| Full log panel | `log.tsx` |
| Sentences, verdict and place on the track for a task's state | `words.ts` |
| Characters | `pixels.tsx` |
| Colours, type and spacing | `styles.css` |

After a change run `npm run build` in `ui/` and commit `src/kodverk/web/`.

The track is ours. beUI has nothing like it.

## Keep it from looking generic

- The muted teal band, and yellow for a question to the person, are the only large coloured areas. The rest is neutral grey. In light mode the band is pale with dark text, in dark mode it is deep with light text.
- Lists are rows separated by thin lines. Do not wrap each row or section in its own card.
- Bands run from edge to edge of the window. What is in them keeps the page's margins (`.w`).
- The checkered strip means the finish: the branch on the track, the end of a review, the limit of a plan. Nowhere else.
- No gradients, glows, tilting, magnetic buttons, confetti or decorative icons, even though beUI offers them.
- Notices are one yellow band under the header, one at a time. They never cover the work.
- Do not show the same information twice, or large statistics nobody acts on.

## Look

`styles.css` sets the same names for the page, for `.track` (the teal band), each in light and dark, and for `.alert` (the yellow band). A part uses the names and looks right in all of them. Never write a fixed white, black or hex colour in a part.

| Token | Light | Dark | On teal, light | On teal, dark | Use |
| --- | --- | --- | --- | --- | --- |
| bg | #fcfcfa | #17191a | #e3eeed | #1f434a | Page, drawer, dialog, band |
| sunk / deep | #f3f4f1 / #e5e7e2 | #1f2223 / #2d3132 | #d5e3e2 / #c5d7d6 | black at 20% / 34% | Grey fields, file names, empty meters, the chosen lane |
| line / edge | #e3e5e0 / #888e89 | #2e3233 / #727a7b | #bfd2d1 / #6d8786 | white at 16% / 50% | Dividers / control borders |
| ink | #1f2524 | #edefee | #1c2b2c | #f3f6f5 | Text, primary buttons |
| soft / mute | #46504e / #5e6765 | #cacfce / #a0a8a7 | #3a4f50 / #48605f | #ccdcdc | Secondary text |
| codex | #3560c9 | #82a4f5 | #3560c9 | #95b4ff | Anything on the Codex plan |
| claude | #b2521f | #ee9767 | #b2521f | #f5a273 | Anything on the Claude plan |
| mark | | | #b98a1d | #f3d271 | Thin yellow lines on the band |
| alert | #f3d271 | #f3d271 | #f3d271 | #f3d271 | Something for the person to do, with dark text |

- Colours are soft on purpose. Strong ones vibrate on a dark page, so do not make them brighter.
- Yellow is only for what waits for the person: a question, a label on the track, the count in the menu, the main button on a teal band. Once it is answered or merged, the yellow goes. Switches and the chosen agent on the Agents page are the exceptions.
- Blue always means the Codex plan and orange always means the Claude plan. Never use either for decoration, links or status. Always show a name or letter too, so colour is not the only signal.
- White text on a plan colour uses the light-theme value in both themes.
- Headings are Sofia Sans Extra Condensed 800, text is Inter, and logs, code and paths are JetBrains Mono. Page titles are 38 to 64px, section titles 32px or smaller, controls 15 to 16px, and nothing is below 12px. Bundle the fonts. The page must work offline.
- Buttons, fields and menus have 8px corners, message bubbles 18px, panels 10px. Bands and bars have none.
- Controls are at least 44px high, or 40px inside the menu bar.
- Movement follows beUI: `cubic-bezier(.16,1,.3,1)` for entering and moving, a small spring for presses and checks.

## How it behaves

- One action has one name everywhere. It is "Change agent" on the plan and on the board, and it opens the same dialog. Never bring back "Give to".
- A choice between agents shows what helps the person choose: who has the matching skill, who is busy, and who is out of limit and until when.
- The system fills in what it can. File scopes are set by the manager, shown as one quiet line ("Only touches scripts/backup.sh") and edited only on request, with a sentence on why they exist.
- The Goal page is a conversation. The person's messages sit right in teal bubbles, the manager's answers are plain text beside its character, and each plan or its running tasks sit under the message they belong to. The goals stand in a list on the left, like chats. The person tried a version with a big title, a full-width plan and the goals behind a button, and found it confusing. The newest round opens with one grey box that says what is next and holds its yellow button: Start, Review or See what to do. Every command that Start approves is listed there. Task rows stay short, with the rest under “Details”. Earlier rounds fold to one line once everything in them is merged. A yellow dot in the list marks goals that wait for the person. The message box stays at the bottom, grows with the text, sends with Enter and keeps unsent text. Never make the person start over to change a result.
- Lists that grow need a way through. The skills list has a search, used or not used, and one agent, and stays beside the open skill. Suggested notes show the three newest. Buttons that repeat in every row are outlined, never yellow.
- Do not use words that also mean a price or a plan for a state. An agent without work has "no task", not "free".
- Review lists every problem first, in one place, with a link to its line. The person never has to look for it in the changes. The remark at the line is grey, because the yellow one above already asks.
- Never offer a button that asks an agent for the same thing again after a round that changed nothing. Say that it is the person’s call.
- One primary button per panel, placed at the top where it is visible without scrolling.
- Starting, merging and deleting happen only when the person asks. Deleting needs a second confirming press. Stopping an agent or changing it never loses work, and the screen says so.
- "Merge into main" merges on this computer and never pushes. The button uses the real branch name, and a line near it says nothing is pushed.
- Every task has a full log, opened from "Full log" on the Goal page and the Board, or from "See how it was done" in Review. It stays after the task is merged or discarded. An agent's name on the Board, or "Everything it did in this project" on the Agents page, opens all of its tasks. "How the manager worked this out" opens the planning log of a message. It lists thinking, files read and changed, commands and results in order, with a heading for each task. New lines scroll into view unless the person scrolled up. "Show its thinking" hides or shows the reasoning.
- Thinking is a summary from the model, and the log says so. If a client sends none, show the actions alone and never invent reasoning. Sources: `codex exec --json` reasoning items, and Claude Code `stream-json` with `--thinking-display summarized`.
- Limits stay in the header on every screen. Alerts name the plan, the percentage and the window.
- Never show a number the engine did not report. Before a limit is known, say "Not known yet". Label per-agent usage as an estimate.
- Show live state from the engine. If the connection drops, say so and show when the data was last updated.

## Words

- Use plain verbs and sentence case: "Merge into main", "Ask for changes". A button says exactly what happens.
- Name things the way the person would. Say "its own copy of the project", not "worktree".
- An empty screen says what will appear there and offers the next step.
- An error says what happened and how to fix it. No apologies and no vague messages.
- Use curly quotes and a real ellipsis (…). Work in progress ends with one: "Planning…".

## Quality rules

Accessibility
- Use real buttons, links, inputs and labels. Icon-only buttons need an `aria-label`.
- Text contrast is at least 4.5:1, bars and icons 3:1, in both themes.
- Keyboard focus is always visible and never hidden behind a header or notice. Include a skip link.
- Dialogs and the drawer keep focus inside. Escape closes them and focus returns to the button that opened them.
- Alerts use `role="status"`. Logs use `role="log"`.

Forms
- Labels sit above fields. Example text ends with "…".
- Turn off spellcheck for paths, skill instructions and names in code. Never block paste.
- Put errors next to the field and focus the first one. Warn before leaving with unsaved edits.

Movement
- Animate only to show a change: a runner moving on, the working dot. The characters are the one exception, and each pose must mean something the page also says in words: typing is working, sitting is free, waving with “!” needs the person, the baton is a handover, sleeping is out of limit, one cheer is started or merged. Never add one as decoration. Draw new poses in `ui/pixels/draw.py`, always at a whole-number size.
- Animate `transform` and `opacity`, list the properties, and stop all of it under `prefers-reduced-motion`.

Layout and content
- It works from 360px wide with no sideways page scroll. The track and diffs scroll inside their own box on a phone.
- Long names wrap. Test with an empty list, one item, ten agents and a very long title.
- Percentages use tabular numbers. Dates and times use `Intl.DateTimeFormat`.
- The open screen and selected task are in the URL, so reload and Back work.
- Agent output, file names and diffs are untrusted text. Render them as text, never as HTML.

## Reviewing a change

1. Open the page and look at every screen you touched, in light and dark, at 1280px and 390px.
2. Go through the whole flow with the keyboard: plan, start, change agent, review, merge.
3. Check each rule above. Report failures as `file:line`, what is wrong and the fix.
4. Remove one thing that does not help the person decide or act.

## Credits

Components and motion: beUI by Saurabh Chauhan (MIT). Adapted from Anthropic's frontend-design skill (Apache 2.0, github.com/anthropics/skills) and Vercel's Web Interface Guidelines (MIT, Copyright (c) 2025 Vercel Labs, github.com/vercel-labs/web-interface-guidelines). Their licences are in `THIRD-PARTY-LICENSES.txt` beside this file. Changes: rewritten and shortened for Kodverk, with its own colours, wording and behaviour. Sentence case replaces Vercel's Title Case.
