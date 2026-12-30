import { type ReactNode, useState } from "react";
import { Button } from "@/components/button";
import { type LogOf, PLAN, type State, type Task, clock, count, go, useAction } from "./api";
import { Confirm, Empty, Head, Notice, Picker, Quiet, Step, Trouble } from "./parts";
import { Track } from "./track";
import { HALTED, advice, alarming, onTrack, sentence, tally } from "./words";


function Pane({ state, task: t, lane, onPick, onLog }: { state: State; task: Task; lane: number; onPick: () => void; onLog: (of: LogOf) => void }) {
  const { run, busy, error } = useAction();
  const done = t.state === "review" || t.state === "merged";
  const halted = HALTED.includes(t.state);
  const send = (action: string, extra = {}) => run(action, { task: t.id, ...extra });
  return (
    <section aria-label={t.title} className="flex min-w-0 flex-col gap-4">
      <div className="flex flex-wrap items-start justify-between gap-x-4 gap-y-3">
        <div className="min-w-0 flex-1 basis-[260px]">
          <h2>Lane {lane}{t.state === "working" ? ", live" : ""}</h2>
          <h3 className="mt-2 [overflow-wrap:anywhere]">{t.title}</h3>
          <span className={alarming(t) ? "font-medium text-del" : "text-soft"}>{sentence(state, t)}</span>
        </div>
        <div className="flex flex-wrap gap-2">
          {!done && t.state !== "outside" ? <Button variant="outline" disabled={!!busy} onClick={onPick} aria-label={`Change agent for ${t.title}`}>Change agent</Button> : null}
          {t.steps ? <Button variant="outline" onClick={() => onLog({ task: t.id, title: t.title })}>Full log</Button> : null}
          {t.state === "working" ? <Button variant="outline" disabled={!!busy} onClick={() => send("stop")}>{busy === "stop" ? "Stopping…" : "Stop"}</Button> : null}
          {halted && t.state !== "outside" ? <Button disabled={!!busy} onClick={() => send("resume")}>{t.state === "failed" ? "Try again" : "Continue"}</Button> : null}
          {t.state === "review" ? <Button onClick={() => go("review", t.id)}>Review</Button> : null}
          {t.state === "merged" && !t.nothing ? <Button variant="outline" onClick={() => go("review", t.id)}>See changes</Button> : null}
          {halted || t.state === "queued" || t.state === "waiting" ? <Confirm label="Discard" sure="Yes, discard this task" disabled={!!busy} onConfirm={() => send("discard")} /> : null}
        </div>
      </div>
      <Trouble error={error} />
      {t.state === "outside" ? (
        <div className="alert flex flex-col gap-3 rounded-[10px] p-4">
          <span>Changed outside its task: <span className="code [overflow-wrap:anywhere]">{t.stop?.files?.join(", ")}</span></span>
          <span className="flex flex-wrap gap-2">
            <Button disabled={!!busy} onClick={() => send("outside", { allow: true })}>Allow these files</Button>
            <Button variant="outline" disabled={!!busy} onClick={() => send("outside", { allow: false })}>Ask it to undo them</Button>
          </span>
        </div>
      ) : null}
      {t.state === "failed" ? <p className="rounded-[10px] bg-del-bg px-4 py-2.5 whitespace-pre-wrap text-del [overflow-wrap:anywhere]">{t.stop?.text}</p> : null}
      {t.steps || t.state === "working" ? (
        <div>
          {t.state === "working" ? <span className="shine mb-1.5 block w-fit text-[15px] font-medium">{t.asks?.length ? "Waiting for your permission" : t.reviewing ? "In review…" : t.checking ? "Checking…" : "Working…"}</span> : null}
          <div role="log" aria-label={`Live activity on ${t.title}`} className="border-b border-line">
            {t.recent.map((e, i) => <Step key={`${t.steps - t.recent.length + i}`} event={e} short />)}
            {t.recent.length ? null : <p className="border-t border-line py-2 text-[15px] text-mute">Opening its own copy of the project</p>}
          </div>
        </div>
      ) : null}
    </section>
  );
}

/** What happened while the person was away, newest first. */
function Feed({ state, tasks }: { state: State; tasks: Task[] }) {
  const news: { key: string; at: number; line: ReactNode }[] = [];
  for (const t of tasks) {
    t.spans.forEach((s, i) => {
      const from = t.spans[i - 1];
      if (from && from.agent !== s.agent) news.push({ key: `${t.id}-${i}`, at: s.start, line: <><b className="font-semibold">{s.name}</b> took over “{t.title}” from {from.name}{from.client !== s.client ? `, so it moved from ${PLAN[from.client]} to ${PLAN[s.client]}` : ""}</> });
    });
    const last = t.spans[t.spans.length - 1];
    if (last && (t.state === "review" || t.state === "merged")) news.push({ key: t.id, at: last.end, line: <><b className="font-semibold">{last.name}</b> finished “{t.title}”. {t.state === "merged" ? (t.nothing ? "You marked it as done." : `You merged it into ${t.base}.`) : <span className={alarming(t) ? "text-del" : ""}>{advice(t).why}</span>}</> });
  }
  if (!news.length) return null;
  return (
    <section aria-label="What the agents left you">
      <h2>What the agents left you</h2>
      <ul className="mt-4 border-b border-line">
        {news.sort((a, b) => b.at - a.at).slice(0, 6).map((n) => (
          <li key={n.key} className="grid grid-cols-[auto_minmax(0,1fr)] gap-x-3 border-t border-line py-2.5">
            <time className="min-w-[42px] text-sm leading-6 text-mute">{clock(new Date(n.at * 1000).toISOString(), true)}</time><span className="[overflow-wrap:anywhere]">{n.line}</span>
          </li>
        ))}
      </ul>
    </section>
  );
}

export function Board({ state, focus, onLog }: { state: State; focus: string; onLog: (of: LogOf) => void }) {
  const { run, busy, error } = useAction();
  const [pick, setPick] = useState<string | null>(null);
  const tasks = onTrack(state, focus);
  const planned = state.goal.turns.some((t) => t.state === "planned");
  const working = tasks.filter((t) => t.state === "working");
  const review = tasks.filter((t) => t.state === "review");
  const paused = tasks.filter((t) => ["stopped", "closed"].includes(t.state));
  const agent = state.agents.find((a) => a.id === working[0]?.agent);
  const picked = tasks.find((t) => t.id === pick);
  const panes = tasks.filter((t) => t.state === "working" || HALTED.includes(t.state) || t.id === focus).sort((a, b) => Number(b.id === focus) - Number(a.id === focus));
  const lane = (id: string) => tasks.findIndex((t) => t.id === id) + 1;
  const asks = tasks.filter((t) => t.asks?.length);
  const asker = state.agents.find((a) => a.id === asks[0]?.asks?.[0].agent)?.name ?? "An agent";
  const title = !tasks.length ? "The track is empty" : asks.length ? (asks.length === 1 ? `${asker} is waiting for your answer` : `${asks.length} agents wait for your answer`)
    : review.length ? (review.length === 1 ? "One task is at the finish line" : `${review.length} tasks are at the finish line`)
    : working.length > 1 ? `${working.length} agents are running` : working.length ? `${agent?.name ?? "An agent"} is running`
    : tasks.every((t) => t.state === "merged") ? "Every task is home" : "No agent is running";
  const counts = tally(tasks);

  return (
    <section className="flex flex-col">
      {state.banner ? <Notice actions={<Button variant="outline" onClick={() => run("settings", { banner: "" })}>Got it</Button>}>{state.banner}</Notice> : null}
      <Head title={title} actions={<>
        {working.length ? <Button variant="outline" disabled={!!busy} onClick={() => run("stop-all")}>{busy === "stop-all" ? "Stopping…" : "Stop everything"}</Button> : null}
        {!working.length && paused.length > 1 ? <Button variant={review.length ? "outline" : "primary"} disabled={!!busy} onClick={() => run("resume-all")}>Continue all</Button> : null}
        {review.length ? <Button onClick={() => go("review", review.length === 1 ? review[0].id : "")}>Review {count(review.length, "task")}</Button> : null}
      </>}>
        {tasks.length ? <span className="line-clamp-3">{state.goal.title}. {count(tasks.length, "task")}: {counts}.</span> : planned ? "Your plan is ready. Press Start on it and its tasks line up here." : "Every task of a plan gets its own lane here, from the first line to your review."}
        {state.free ? <span className="flex flex-wrap items-center gap-x-2">Agents don’t ask for permission until you close Kodverk. <Quiet disabled={!!busy} onClick={() => run("allow-all", { on: false })}>Ask me again</Quiet></span> : null}
        <Trouble error={error} />
      </Head>
      {tasks.length ? (
        <>
          <Track state={state} tasks={tasks} focus={focus} onTask={(id) => go("board", id === focus ? "" : id)} onAgent={(agent) => onLog({ agent })} />
          <div className="w cols pt-9 pb-12">
            {panes.map((t) => <Pane key={t.id} state={state} task={t} lane={lane(t.id)} onPick={() => setPick(t.id)} onLog={onLog} />)}
            <Feed state={state} tasks={tasks} />
          </div>
        </>
      ) : (
        <>
          <div aria-hidden="true" className="track">{[1, 2, 3].map((n) => <div key={n} className="lane h-24 items-center border-t-2 border-line"><span className="big text-center text-[64px] text-ink/30">{n}</span><span className="col-span-2" /><span className="finish h-[calc(100%+2px)]" /><span className="h-full bg-sunk" /></div>)}<div className="h-5 border-t-2 border-line" /></div>
          <div className="w py-9"><Empty action={<Button onClick={() => go("goal")}>{planned ? "Open the plan" : "Describe a goal"}</Button>}>{planned ? "The plan is waiting for you on the Goal page." : "Start with a goal. The manager splits it into tasks and picks who runs each one."}</Empty></div>
        </>
      )}
      <Picker state={state} pick={picked ? { title: picked.title, agent: picked.agent, started: picked.spans.length > 0 } : null} onClose={() => setPick(null)}
        onChoose={(id) => { run("reassign", { task: pick, agent: id }); setPick(null); }} />
    </section>
  );
}
