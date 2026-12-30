import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { Button } from "@/components/button";
import { Checkbox } from "@/components/checkbox";
import { type Client, type Draft, type Hire, PLAN, type LogOf, type State, type Task, type Turn, count, go, list, moment, tokens, useAction, useText } from "./api";
import { Ideas } from "./memory";
import { Badge, Dot, Icon, ListItem, ManagerSelect, ModelSelect, Picker, Quiet, Step, Trouble } from "./parts";
import { AttachButton, Sent, Unsent, paste, useDrop, useFiles } from "./files";
import { Manager, type Pose, taskPose, useBecame, useCharacters } from "./pixels";
import { alarming, sentence, shout, tally } from "./words";

const PROGRESS: Record<string, string> = {
  planning: "Planning…", planned: "Plan ready", working: "Working", review: "Ready to review", stopped: "Stopped", merged: "Merged",
};

/** Goals in these states wait for the person. */
const YOURS = ["planned", "review", "stopped"];

type OnLog = (of: LogOf) => void;

export function Goal({ state, onLog }: { state: State; onLog: OnLog }) {
  const { goal, goals } = state;
  const { run, busy, error } = useAction();
  const [listing, setListing] = useState(false);
  const last = goal.turns[goal.turns.length - 1];
  const end = useRef<HTMLDivElement>(null);
  const before = useRef("");
  useEffect(() => {
    // Bring the newest message to the top, but leave the page alone while agents work.
    const frame = requestAnimationFrame(() => {
      const calm = before.current !== goal.id || matchMedia("(prefers-reduced-motion: reduce)").matches;
      end.current?.scrollIntoView({ block: "start", behavior: calm ? "auto" : "smooth" });
      before.current = goal.id;
    });
    return () => cancelAnimationFrame(frame);
  }, [goal.id, goal.turns.length, last?.state]);
  const open = async (id: string) => {
    setListing(false);
    if (id !== goal.id) await run("open-goal", { goal: id });
  };
  const start = async () => {
    setListing(false);
    await run("new-goal");
    document.getElementById("message")?.focus();
  };
  return (
    <section className="w split flex-1 pt-6 max-[899px]:grid-rows-[auto_1fr]">
      {goals.length ? (
        <div className="flex min-w-0 flex-col gap-1 self-start min-[900px]:sticky min-[900px]:top-[calc(var(--head)+16px)] min-[900px]:max-h-[calc(100vh-var(--head)-32px)]">
          <div className="flex items-center gap-2.5 min-[900px]:mb-2.5">
            <Button variant="outline" disabled={!!busy || !goal.turns.length} onClick={start}>New goal</Button>
            <Quiet className="min-[900px]:hidden" aria-expanded={listing} onClick={() => setListing(!listing)}>{listing ? "Hide goals" : `All goals (${goals.length})`}</Quiet>
          </div>
          <Trouble error={error} />
          <nav aria-label="Your goals" className={`flex min-h-0 flex-col gap-1 min-[900px]:overflow-y-auto ${listing ? "" : "max-[899px]:hidden"}`}>
            {goals.map((g) => (
              <ListItem key={g.id} on={g.id === goal.id} onClick={() => open(g.id)}>
                <span className="min-w-0 flex-1">
                  <span className="line-clamp-2 leading-snug [overflow-wrap:anywhere]">{g.title}</span>
                  <span className="mt-0.5 block text-sm font-normal text-mute">{[PROGRESS[g.state], moment(g.at)].filter(Boolean).join(", ")}</span>
                </span>
                {YOURS.includes(g.state) ? <span aria-hidden="true" className="size-2.5 shrink-0 rounded-full bg-mark" /> : null}
              </ListItem>
            ))}
          </nav>
        </div>
      ) : null}
      <div className={`mx-auto flex w-full max-w-[820px] min-w-0 flex-1 flex-col ${goals.length ? "" : "col-span-full"} ${goal.turns.length ? "" : "pt-[clamp(8px,7vh,80px)] pb-12"}`}>
        {goal.turns.length ? (
          <>
            <h1 className="sr-only">{goal.title}</h1>
            <ol key={goal.id} aria-label="Messages" className="flex flex-1 flex-col gap-10 pb-8">
              {goal.turns.map((turn) => (
                <li key={turn.id} className="flex flex-col gap-5">
                  {turn === last ? <div ref={end} className="-mb-5 scroll-mt-6" /> : null}
                  <Message state={state} turn={turn} last={turn === last} onLog={onLog} />
                </li>
              ))}
            </ol>
            <div className="sticky bottom-0 z-10 bg-bg pt-2 pb-4"><Composer key={goal.id} state={state} /></div>
          </>
        ) : (
          <>
            <div className="flex items-center gap-4 pb-6">
              <Manager pose="wait" zoom={3} className="-mt-3 max-sm:hidden" />
              <div className="min-w-0">
                <h1 className="!text-[clamp(34px,3.4vw,46px)]">What do you want done?</h1>
                <p className="mt-2 text-soft">Write it like a message. The manager splits it into tasks and picks the agents. You approve before anything runs.</p>
              </div>
            </div>
            <Composer key={goal.id} state={state} fresh />
          </>
        )}
      </div>
    </section>
  );
}

/** What the person wrote. Long text stays folded. */
function Text({ text }: { text: string }) {
  const [whole, setWhole] = useState(false);
  const long = text.length > 700 || text.split("\n").length > 9;
  if (!text) return null;
  return (
    <>
      <p className={`whitespace-pre-wrap [overflow-wrap:anywhere] ${long && !whole ? "line-clamp-6" : ""}`}><span className="sr-only">You wrote: </span>{text}</p>
      {long ? <Quiet className="-ml-2.5 text-sm" aria-expanded={whole} onClick={() => setWhole(!whole)}>{whole ? "Show less" : "Show all"}</Quiet> : null}
    </>
  );
}

/** What the manager is doing about the newest message. */
const MANAGER: Partial<Record<Turn["state"], Pose>> = { planning: "plan", planned: "ready", failed: "needs" };

/** The person's message, then the manager's answer and what came of it. */
function Message({ state, turn, last, onLog }: { state: State; turn: Turn; last: boolean; onLog: OnLog }) {
  const { run, busy, error } = useAction();
  const planned = useBecame(turn.state === "planned"), started = useBecame(turn.state === "started");
  // A task the person added has no message, and the manager had no part in it.
  const manager = useCharacters() && last && !!turn.text;
  const planning = turn.state === "planning";
  return (
    <>
      {turn.text ? (
        <div className="flex max-w-[88%] flex-col items-end gap-1.5 self-end">
          <div className="track max-w-full rounded-[18px] rounded-br-[4px] px-[18px] py-3"><Text text={turn.text} /></div>
          {turn.files?.length ? <Sent files={turn.files} /> : null}
          <span className="pr-1 text-[13px] text-mute">{moment(turn.at)}</span>
        </div>
      ) : null}
      {planning || turn.reply || turn.instead || turn.steps ? (
        <div className="flex items-start gap-3.5">
          {manager ? <Manager pose={MANAGER[turn.state] ?? "wait"} className="-mt-4" /> : null}
          <div className="flex min-w-0 flex-1 flex-col gap-2">
            {planning ? <p role="status"><span className="shine font-medium">{turn.retry ? "The connection was lost. The manager tries again by itself…" : `The manager is reading ${state.project} and working out who should do this…`}</span></p> : null}
            {turn.recent?.map((e) => <Step key={turn.steps} event={e} short />)}
            {turn.reply ? <p className="max-w-[68ch] whitespace-pre-wrap [overflow-wrap:anywhere]"><span className="sr-only">The manager answered: </span>{turn.reply}</p> : null}
            {turn.instead && turn.planner ? <p className="text-sm text-mute">{PLAN[turn.planner]} {planning ? "plans" : "planned"} this, because {PLAN[turn.instead]} is out of limit.</p> : null}
            {turn.steps ? <span className="flex flex-wrap items-center gap-x-2 text-sm text-mute"><Quiet className="-ml-2.5 text-ink" onClick={() => onLog({ plan: turn.id })}>{planning ? "Follow the manager" : "How the manager worked this out"}</Quiet>{tokens(turn.tokens)}</span> : null}
          </div>
        </div>
      ) : null}
      {turn.state === "failed" ? (
        <div role="alert" className="flex flex-wrap items-center gap-x-4 gap-y-2 rounded-[10px] bg-del-bg px-4 py-2 text-del">
          <span className="min-w-0 flex-1 basis-60 py-1 [overflow-wrap:anywhere]">{turn.error}</span>
          {last ? <Quiet disabled={!!busy} onClick={() => run("plan", { goal: turn.text, files: turn.files?.map((f) => f.id) ?? [] })}>Try again</Quiet> : null}
        </div>
      ) : null}
      <Trouble error={error} />
      {turn.state === "planned" ? <Plan state={state} turn={turn} fresh={planned} /> : null}
      {turn.state === "started" ? <Work state={state} turn={turn} last={last} fresh={started} onLog={onLog} /> : null}
      <Ideas className="" ideas={state.memory?.ideas.filter((n) => n.goal === state.goal.id && n.turn === turn.id)} />
      {turn.state === "replaced" ? <p className="text-mute">This plan of {count(turn.drafts.length, "task")} was replaced by a newer one.</p> : null}
      {turn.state === "dropped" ? <p className="text-mute">You removed every task from this plan.</p> : null}
    </>
  );
}

const asAgent = (h: Hire) => ({ id: h.key, name: h.name, client: h.client, model: h.model, job: h.job, skills: [], perms: [], backup: "", on: true });

/** An agent the manager would like to have. Start adds it. */
function NewAgent({ state, hire: h, titles }: { state: State; hire: Hire; titles: string[] }) {
  const { run, busy, error } = useAction();
  const instead = state.agents.find((a) => a.id === h.instead)?.name ?? "another agent";
  return (
    <li className="flex flex-wrap items-start gap-x-4 gap-y-3 border-t border-line py-4">
      <Badge agent={asAgent(h)} />
      <div className="flex min-w-0 flex-1 basis-64 flex-col gap-1 [overflow-wrap:anywhere]">
        <h3>New agent: {h.name}</h3>
        {h.why ? <p>{h.why}</p> : null}
        <p className="text-sm text-soft">{h.job}</p>
        <p className="text-sm text-soft">{titles.length === 1 ? "Its task" : "Its tasks"}: {list(titles)}</p>
        <Trouble error={error} />
      </div>
      <div className="flex min-w-0 basis-[220px] flex-col gap-1 max-sm:grow">
        <label htmlFor={`runs${h.key}`} className="text-sm font-medium">Runs on</label>
        <ModelSelect id={`runs${h.key}`} state={state} value={h} className="w-full" onChange={(client: Client, model: string) => run("hire", { key: h.key, values: { client, model } })} />
        <Quiet className="-ml-2.5 self-start text-sm" disabled={!!busy} onClick={() => run("drop-hire", { key: h.key })}>Use {instead} instead</Quiet>
      </div>
    </li>
  );
}

function Plan({ state: now, turn, fresh }: { state: State; turn: Turn; fresh: boolean }) {
  const [pick, setPick] = useState<string | null>(null);
  const { run, busy, error } = useAction();
  const { drafts } = turn;
  const hires = (turn.hires ?? []).filter((h) => drafts.some((d) => d.agent === h.key));
  // Suggested agents can be picked for any task of this plan, like the others.
  const state = { ...now, agents: [...now.agents, ...(turn.hires ?? []).map(asAgent)] };
  const checks = [...new Set(drafts.flatMap((d) => d.checks))];
  const names = [...new Set(drafts.map((d) => state.agents.find((a) => a.id === d.agent)?.name ?? ""))];
  const picked = drafts.find((d) => d.key === pick);
  const planning = state.goal.turns.some((t) => t.state === "planning");
  const start = () => {
    if (document.activeElement instanceof HTMLElement) document.activeElement.blur();
    return run("start", { checks, agents: hires.map((h) => `${h.key} ${h.client} ${h.model}`) });
  };
  return (
    <div className="enter flex flex-col gap-3">
      <div className="flex flex-wrap items-center gap-x-6 gap-y-3 rounded-[10px] bg-sunk py-4 pr-4 pl-5">
        <div className="min-w-0 flex-1 basis-72">
          <h2 className="text-[26px]">{count(drafts.length, "task")}, ready to start</h2>
          <p className="mt-1.5 text-[15px] text-soft">
            Change anything you like, or say what to change below.
            {hires.length ? ` Start adds ${list(hires.map((h) => h.name))} to your agents.` : ""}
          </p>
        </div>
        <Button variant="signal" size="lg" className="px-7 max-sm:w-full" disabled={!!busy || planning} onClick={start}>{names.length === 1 ? `Start ${names[0]}` : `Start ${names.length} agents`}</Button>
        {checks.length ? (
          <div className="w-full border-t border-line pt-3 text-sm text-soft">
            <p>Start also lets Kodverk run {checks.length === 1 ? "this command" : "these commands"} on this Mac, to check the finished work:</p>
            <ul className="mt-2 flex flex-col items-start gap-1.5">{checks.map((c) => <li key={c} className="code chip">{c}</li>)}</ul>
          </div>
        ) : null}
      </div>
      <Trouble error={error} />
      {hires.length ? <ul aria-label="New agents" className="[&>li:first-child]:border-t-0">{hires.map((h) => <NewAgent key={h.key} state={state} hire={h} titles={drafts.filter((d) => d.agent === h.key).map((d) => d.title)} />)}</ul> : null}
      <div>
        <ol className={`border-b border-line ${hires.length ? "" : "[&>li:first-child]:border-t-0"}`}>{drafts.map((d, i) => <DraftRow key={d.key} number={i + 1} hello={fresh ? i * 300 : undefined} state={state} draft={d} drafts={drafts} onPick={() => setPick(d.key)} />)}</ol>
        <Quiet className="mt-1.5 -ml-2.5" onClick={() => run("add-draft")}>Add a task</Quiet>
      </div>
      <Picker state={state} pick={picked ? { title: picked.title, agent: picked.agent, started: false } : null} onClose={() => setPick(null)}
        onChoose={(agent) => { run("draft", { key: pick, values: { agent } }); setPick(null); }} />
    </div>
  );
}

/** The one thing to do next, or what is going on when there is nothing to do. */
function Next({ state, tasks }: { state: State; tasks: Task[] }) {
  const having = (what: Task["state"]) => tasks.filter((t) => t.state === what);
  const asks = tasks.filter((t) => t.asks?.length), review = having("review"), working = having("working");
  const stuck = tasks.filter((t) => !["review", "working", "merged"].includes(t.state) && shout(state, t, () => 0).need);
  const [title, action] = asks.length ? [`${asks.length === 1 ? "One agent waits" : `${asks.length} agents wait`} for your answer above`, null]
    : review.length ? [`${count(review.length, "task")} ready for you`, <Button variant="signal" size="lg" className="px-7 max-sm:w-full" onClick={() => go("review", review.length === 1 ? review[0].id : "")}>Review {count(review.length, "task")}</Button>]
    : stuck.length ? [`${count(stuck.length, "task")} stopped`, <Button variant="signal" size="lg" className="px-7 max-sm:w-full" onClick={() => go("board", stuck[0].id)}>See what to do</Button>]
    : working.length ? [`${count(working.length, "agent")} working`, <Button variant="outline" className="max-sm:w-full" onClick={() => go("board")}>Watch on the board</Button>]
    : tasks.every((t) => t.state === "merged") ? ["All done", null] : ["Up next", null];
  return (
    <div className="flex flex-wrap items-center gap-x-6 gap-y-3 rounded-[10px] bg-sunk py-4 pr-4 pl-5">
      <div className="min-w-0 flex-1 basis-72">
        <h2 className="text-[26px]">{title}</h2>
        <p className="mt-1.5 text-[15px] text-soft">{title === "All done" ? "Ask for a change below, or start a new goal." : `${count(tasks.length, "task")}: ${tally(tasks)}.`}</p>
      </div>
      {action}
    </div>
  );
}

/** A plan that was started: how each task is doing, and the way to its changes. */
function Work({ state, turn, last, fresh, onLog }: { state: State; turn: Turn; last: boolean; fresh: boolean; onLog: OnLog }) {
  const rows = turn.drafts.map((d) => ({ draft: d, task: state.tasks.find((t) => t.id === d.task) }));
  const tasks = rows.flatMap((r) => r.task ?? []);
  // A finished round folds away once the person has moved on to the next message.
  const over = !last && tasks.every((t) => t.state === "merged");
  const [open, setOpen] = useState(false);
  const gone = rows.length - tasks.length;
  // A single task to review has its button in the box above.
  const reviews = tasks.filter((t) => t.state === "review").length;
  return (
    <div className="enter flex flex-col gap-3">
      {last && tasks.length ? <Next state={state} tasks={tasks} /> : null}
      {over ? (
        <p className="flex flex-wrap items-center gap-x-2.5 text-soft">
          {tasks.length ? <Icon name="result" className="text-ok" /> : null}
          {[tasks.length ? `${count(tasks.length, "task")} merged` : "", gone ? `${gone} discarded` : ""].filter(Boolean).join(", ")}
          <Quiet className="text-sm" aria-expanded={open} onClick={() => setOpen(!open)}>{open ? "Hide" : "Show"}</Quiet>
        </p>
      ) : null}
      {over && !open ? null : (
      <ol aria-label="Tasks" className={`border-b border-line ${last && tasks.length ? "[&>li:first-child]:border-t-0" : ""}`}>
        {rows.map(({ draft: d, task: t }, i) => {
          const agent = state.agents.find((a) => a.id === (t?.agent ?? d.agent));
          const done = t?.state === "review" || t?.state === "merged", title = t?.title ?? d.title;
          return (
            <li key={d.key} className="flex flex-wrap items-center gap-x-5 gap-y-2 border-t border-line pt-3 pb-2">
              <Badge agent={agent} pose={taskPose(state, t)} once={fresh ? "done" : undefined} delay={i * 350} className="self-start" />
              <div className="min-w-0 flex-1 basis-60">
                <h3 className="text-lg leading-snug [overflow-wrap:anywhere]">{title}</h3>
                <span className={`block ${alarming(t) ? "font-medium text-del" : "text-soft"}`}>{t ? sentence(state, t) : "You discarded this task"}</span>
                {done && t.summary ? <p className="mt-1 line-clamp-3 whitespace-pre-wrap [overflow-wrap:anywhere]">{t.summary}</p> : null}
                <span className="flex flex-wrap items-center gap-x-2 text-sm text-mute">
                  {t?.state === "merged" && !t.nothing ? <Quiet className="-ml-2.5 text-ink" aria-label={`See changes of ${title}`} onClick={() => go("review", t.id)}>See changes</Quiet> : null}
                  {t && !done ? <Quiet className="-ml-2.5 text-ink" aria-label={`Open ${title} on the board`} onClick={() => go("board", t.id)}>Open on board</Quiet> : null}
                  {(t ? t.steps : d.task) ? <Quiet className="text-ink first:-ml-2.5" aria-label={`Full log of ${title}`} onClick={() => onLog({ task: d.task!, title })}>Full log</Quiet> : null}
                  {done ? tokens(all(t.tokens)) : null}
                </span>
              </div>
              {t?.state === "review" && !(last && reviews === 1) ? <Button variant="outline" aria-label={`Review ${title}`} onClick={() => go("review", t.id)}>Review</Button> : null}
            </li>
          );
        })}
      </ol>
      )}
    </div>
  );
}

/** First goals that fit any project, from no risk to a small change. */
const SAMPLES = [
  ["Explain this project", "Read this project and explain in plain words what it does, how its parts fit together, and which three things you would improve first. Do not change any files."],
  ["Check the README", "Compare the README with the code. Correct what is wrong, and add what someone new needs to install and run this project. Change only the README."],
  ["Fix one small bug", "Find one small bug that really affects someone who uses this project. Fix it, and add a test that fails without the fix. If you find none, say so and change nothing."],
] as const;

/** Unsent text survives a change of screen and a reload. */
function useUnsent(key: string) {
  const [text, set] = useState(() => { try { return sessionStorage.getItem(key) ?? ""; } catch { return ""; } });
  return [text, (value: string) => {
    set(value);
    try { value ? sessionStorage.setItem(key, value) : sessionStorage.removeItem(key); } catch { /* Private windows can refuse storage. */ }
  }] as const;
}

function Composer({ state, fresh = false }: { state: State; fresh?: boolean }) {
  const { goal } = state;
  const [text, setText] = useUnsent(`message:${state.folder}:${goal.id}`);
  const attached = useFiles(`files:${state.folder}:${goal.id}`);
  const over = useDrop(attached.add);
  const { run, busy, error } = useAction();
  const box = useRef<HTMLTextAreaElement>(null);
  const planning = goal.turns.some((t) => t.state === "planning");
  useLayoutEffect(() => {
    const el = box.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = `${Math.min(el.scrollHeight, innerHeight * 0.4)}px`;
  }, [text, fresh]);
  const send = async () => {
    if (!text.trim() || busy || planning || attached.coming) return;
    if (await run("plan", { goal: text, files: attached.ids })) { setText(""); attached.clear(); }
  };
  return (
    <div className="flex flex-col gap-2">
      <Trouble error={error} />
      <form onSubmit={(e) => { e.preventDefault(); send(); }} className={`rounded-[10px] border-2 transition-colors ${over ? "border-ink bg-sunk" : "border-edge focus-within:border-ink hover:border-ink"}`}>
        {attached.files.length || attached.coming || attached.error ? <div className="flex flex-col gap-1.5 px-3 pt-3"><Unsent of={attached} /></div> : null}
        <label htmlFor="message" className="sr-only">{fresh ? "What do you want done?" : "Message to the manager"}</label>
        <textarea id="message" ref={box} rows={fresh ? 4 : 1} value={text} autoFocus={matchMedia("(pointer: fine)").matches} onChange={(e) => setText(e.target.value)}
          onKeyDown={(e) => {
            // Enter also confirms a word in some keyboards. That must not send.
            if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) { e.preventDefault(); send(); }
          }}
          onPaste={paste(attached.add)}
          placeholder={over ? "Drop to attach" : fresh ? "Describe the result you want…" : "Ask for a change…"}
          className={`block w-full resize-none !border-0 !bg-transparent !px-5 !pt-4 !pb-1 leading-normal focus-visible:outline-none`} />
        <div className="flex flex-wrap items-center justify-between gap-2 py-2 pr-2 pl-2">
          <span className="flex min-w-0 flex-1 items-center gap-1 text-sm">
            <AttachButton add={attached.add} />
            <label htmlFor="manager" className="shrink-0 text-mute">Planned by</label>
            <ManagerSelect id="manager" state={state} disabled={planning} className="min-w-0 max-w-full rounded-lg !border-transparent !bg-transparent !px-2 !text-sm font-medium text-ellipsis hover:!bg-sunk" />
          </span>
          {planning ? <Button type="button" variant="outline" disabled={!!busy} onClick={() => run("stop-planning")}>Stop planning</Button>
            : <Button type="submit" disabled={!text.trim() || !!busy || !!attached.coming}>Send</Button>}
        </div>
      </form>
      <div className="flex flex-wrap items-center justify-between gap-x-4 px-3 text-[13px] text-mute">
        <span className="max-sm:hidden">Enter sends, Shift+Enter starts a new line. Drop files or paste a screenshot to attach.</span>
        {fresh ? <Quiet className="-mr-2.5 text-sm text-ink max-sm:-ml-2.5" onClick={() => run("add-draft")}>Add a task yourself</Quiet> : null}
      </div>
      {fresh && !text ? (
        <div className="flex flex-col gap-2.5 pt-6">
          <p id="samples" className="text-soft">Not sure what to ask? Each of these fills in the box. Nothing starts yet.</p>
          <div role="group" aria-labelledby="samples" className="flex flex-wrap gap-2.5">
            {SAMPLES.map(([name, goal]) => <Button key={name} variant="outline" onClick={() => { setText(goal); box.current?.focus(); }}>{name}</Button>)}
          </div>
        </div>
      ) : null}
    </div>
  );
}

const all = (used: Task["tokens"]) => used && { new: used.work.new + used.review.new, cached: used.work.cached + used.review.cached };
const words = (text: string) => text.split(",").map((x) => x.trim()).filter(Boolean);
const lines = (text: string) => text.split("\n").map((x) => x.trim()).filter(Boolean);

/** One task of a plan that has not started, with everything open to change. */
function DraftRow({ state, number, draft: d, drafts, hello, onPick }: { state: State; number: number; hello?: number; draft: Draft; drafts: Draft[]; onPick: () => void }) {
  const [editing, setEditing] = useState(false);
  const { run, error } = useAction();
  const save = (values: object) => run("draft", { key: d.key, values });
  const agent = state.agents.find((a) => a.id === d.agent);
  const title = useText(d.title, (title) => save({ title }));
  const goal = useText(d.goal, (goal) => save({ goal }));
  const files = useText(d.files.join(", "), (text) => save({ files: words(text) }));
  const checks = useText(d.checks.join("\n"), (text) => save({ checks: lines(text) }));
  const sent = state.goal.turns.flatMap((t) => t.files ?? []).filter((f, i, all) => all.findIndex((x) => x.id === f.id) === i);
  const uses = sent.filter((f) => d.attachments?.includes(f.id));
  const after = drafts.filter((x) => d.after.includes(x.key)).map((x) => x.title);
  return (
    <li className="flex flex-wrap items-start gap-x-6 gap-y-2 border-t border-line pt-3 pb-3.5">
      <div className="flex min-w-0 grow-[3] basis-[340px] flex-col gap-0.5">
        <input {...title} aria-label={`Title of task ${number}`} className="-ml-[11px] w-full !border-transparent !bg-transparent !px-2.5 !text-lg font-semibold hover:!border-edge" />
        {d.why ? <span className="text-[15px] text-soft">{d.why}</span> : null}
        {d.wants && agent && agent.client !== d.wants ? <span className="flex gap-1.5 font-medium"><Icon name="note" className="mt-1" />You asked for {PLAN[d.wants]}, but {agent.name} runs on {PLAN[agent.client]}. Choose another agent if that matters.</span> : null}
        {after.length ? <span className="text-[15px] text-soft">Starts after you merge {list(after)}</span> : null}
        <span className="flex flex-wrap items-center gap-x-3 text-sm text-mute">
          <span className="flex min-w-0 gap-1.5"><Icon name="lock" className="mt-0.5" />
            <span className="min-w-0 [overflow-wrap:anywhere]">{d.files.length ? <>Only touches <span className="code text-soft">{d.files[0]}</span>{d.files.length > 1 ? ` and ${d.files.length - 1} more` : ""}</> : "Reads only, changes nothing"}</span>
          </span>
          {uses.length ? <span className="flex gap-1.5"><Icon name="attach" className="mt-0.5" />{count(uses.length, "file")} attached</span> : null}
          <Quiet className="-ml-2.5 text-ink" aria-expanded={editing} aria-label={`${editing ? "Close details of" : "Details of"} ${d.title}`} onClick={() => setEditing(!editing)}>{editing ? "Done" : "Details"}</Quiet>
        </span>
      </div>
      <div className="flex min-w-0 grow basis-[272px] items-center gap-1.5 pt-1">
        <button type="button" onClick={onPick} aria-label={`Change agent for ${d.title}, now ${agent?.name}`}
          className="flex min-h-16 min-w-0 flex-1 items-center gap-3 rounded-lg bg-sunk py-1.5 pr-3.5 pl-2 text-left transition-colors hover:bg-deep">
          <Badge agent={agent} once={hello === undefined ? undefined : "reach"} delay={hello} />
          <span className="min-w-0 flex-1">
            <span className="block leading-snug font-semibold [overflow-wrap:anywhere]">{agent?.name}</span>
            {agent ? <span className="flex items-center gap-[7px] text-sm text-soft"><Dot client={agent.client} />{PLAN[agent.client]}{d.wants === agent.client ? ", as you asked" : ""}</span> : null}
          </span>
          <Icon name="down" />
        </button>
        <button type="button" aria-label={`Remove ${d.title}`} onClick={() => run("remove-draft", { key: d.key })} className="grid size-11 shrink-0 place-items-center rounded-lg hover:bg-deep"><Icon name="close" /></button>
      </div>
      {error ? <div className="w-full"><Trouble error={error} /></div> : null}
      {editing ? (
        <div className="enter mb-1 flex w-full flex-col gap-4 rounded-[10px] bg-sunk p-4">
          <label className="flex flex-col gap-1.5 font-medium">What the agent is told
            <textarea {...goal} rows={4} className="font-normal" />
          </label>
          <label className="flex flex-col gap-1.5 font-medium">Files it is allowed to change
            <input {...files} spellCheck={false} className="code font-normal" placeholder="src/, README.md…" />
            <span className="text-sm font-normal text-soft">This stops two agents from overwriting each other. Use commas, and end folders with a slash, like src/. Leave it empty for a task that only reads.</span>
          </label>
          {sent.length ? (
            <fieldset className="flex flex-col">
              <legend className="font-medium">Attached files it gets</legend>
              {sent.map((f) => (
                <Checkbox key={f.id} className="min-h-11" checked={uses.includes(f)} label={f.name}
                  onCheckedChange={(on) => save({ attachments: sent.filter((x) => (x === f ? on : uses.includes(x))).map((x) => x.id) })} />
              ))}
            </fieldset>
          ) : null}
          <label className="flex flex-col gap-1.5 font-medium">Commands that check the result, one per line
            <textarea {...checks} rows={2} spellCheck={false} className="code font-normal" placeholder="bash tests/backup_test.sh…" />
            <span className="text-sm font-normal text-soft">Kodverk runs these on this Mac with your own access, after the agent finishes.</span>
          </label>
        </div>
      ) : null}
    </li>
  );
}
