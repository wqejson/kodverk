import { Badge } from "./parts";
import { Character, type Pose, useBecame, useMoved } from "./pixels";
import { type State, type Task, PLAN, clientColor, go } from "./api";
import { STEPS, onTrack, place, shout } from "./words";

const POSE: Partial<Record<Task["state"], Pose>> = { review: "needs", failed: "needs", outside: "needs", limit: "sleep", merged: "wait" };

function pose(state: State, t: Task): Pose {
  if (t.asks?.length) return "needs";
  if (t.state === "working") return t.reviewing ? "show" : t.checking ? "jog" : "work";
  const client = state.agents.find((a) => a.id === t.agent)?.client;
  return POSE[t.state] ?? (client && (state.blocked[client] || state.signed_out.includes(client)) ? "sleep" : "wait");
}

/** Who ran which part of the way so far, as shares of it. Neighbours on the same plan are one part. */
function legs(t: Task) {
  const parts: { client: Task["spans"][0]["client"]; size: number }[] = [];
  for (const s of t.spans) {
    const last = parts[parts.length - 1], size = Math.max(s.end - s.start, 1);
    if (last?.client === s.client) last.size += size;
    else parts.push({ client: s.client, size });
  }
  const all = parts.reduce((n, p) => n + p.size, 0);
  // A short leg still has to be seen, because it says that the task changed hands.
  return parts.map((p) => ({ client: p.client, share: Math.max(p.size / all, 0.08) }));
}

/** One lane for each task. The steps are what the engine is really doing, so nothing here is an estimate. */
export function Track({ state, tasks, focus, onTask, onAgent }: { state: State; tasks: Task[]; focus: string; onTask: (id: string) => void; onAgent: (id: string) => void }) {
  const lane = (id: string) => tasks.findIndex((t) => t.id === id) + 1;
  const base = tasks.find((t) => t.base)?.base ?? state.branch;
  return (
    <section aria-label="Tasks on the track" tabIndex={0} className="track relative overflow-x-auto focus-visible:-outline-offset-3">
      <div className="min-w-[1060px] pb-5 max-sm:min-w-[860px]">
        <div aria-hidden="true" className="lane h-11 items-center text-sm text-soft">
          <span className="col-span-2" />
          <span className="relative h-5">{STEPS.map(([name, at]) => <span key={name} className="absolute -translate-x-1/2 whitespace-nowrap" style={{ left: `${at}%` }}>{name}</span>)}</span>
          <span />
          <span className="truncate px-2 text-center font-semibold text-ink">{base}</span>
        </div>
        <ol>{tasks.map((t, i) => <Lane key={t.id} state={state} task={t} number={i + 1} lane={lane} on={t.id === focus} onTask={onTask} onAgent={onAgent} />)}</ol>
      </div>
    </section>
  );
}

function Lane({ state, task: t, number, lane, on, onTask, onAgent }: { state: State; task: Task; number: number; lane: (id: string) => number; on: boolean; onTask: (id: string) => void; onAgent: (id: string) => void }) {
  const agent = state.agents.find((a) => a.id === t.agent);
  const at = place(t), home = t.state === "merged";
  const { text, need } = shout(state, t, lane);
  const parts = legs(t), all = parts.reduce((n, p) => n + p.share, 0);
  const cheer = useBecame(home);
  // After a handover the new runner carries the baton for a moment.
  const taken = useMoved(t.agent, t.spans.length > 0);
  const client = t.spans[t.spans.length - 1]?.client ?? agent?.client;
  const runner = <Character agent={agent} client={client} pose={taken ? "carry" : pose(state, t)} once={cheer ? "done" : undefined} zoom={3} />;
  return (
    <li className={`lane relative h-28 items-center border-t-2 border-line last:border-b-2 ${on ? "bg-deep" : ""}`}>
      <span aria-hidden="true" className={`big text-center ${number > 9 ? "text-[52px]" : "text-[76px]"} ${on ? "text-ink" : "text-ink/55"}`}>{number}</span>
      <div className="min-w-0 pr-2 pl-3">
        <button type="button" aria-pressed={on} onClick={() => onTask(t.id)} title={t.title} className="w-full text-left leading-tight font-semibold after:absolute after:inset-0 hover:underline focus-visible:outline-none focus-visible:after:outline-3 focus-visible:after:-outline-offset-3 focus-visible:after:outline-(--focus)">
          <span className="sr-only">Lane {number}: </span><span className="line-clamp-2 [overflow-wrap:anywhere]">{t.title}</span>
        </button>
        {agent ? <button type="button" aria-label={`Open the full log of ${agent.name}`} onClick={() => onAgent(agent.id)} className="relative z-[2] mt-0.5 min-h-7 max-w-full truncate text-left text-sm text-soft hover:text-ink hover:underline">{agent.name}, {PLAN[client ?? agent.client]}</button> : null}
      </div>
      <div className="relative h-full">
        <span aria-hidden="true" className="run absolute bottom-3.5 left-0 flex h-2.5" style={{ width: `${t.spans.length || home ? at : 0}%` }}>
          {parts.map((p, i) => <span key={i} className="h-full" style={{ width: `${(p.share / all) * 100}%`, background: clientColor(p.client) }} />)}
        </span>
        <span className="run absolute top-3 z-[2] max-w-[60%]" style={at > 30 ? { right: home ? "44px" : `calc(${100 - at}% + 44px)` } : { left: `calc(${at}% + 48px)` }}>
          {need ? <button type="button" onClick={() => (t.state === "review" ? go("review", t.id) : onTask(on ? "" : t.id))} className="min-h-8 rounded-md bg-alert px-3 text-left text-[15px] leading-tight font-semibold text-night hover:bg-[#f8df93]"><span className="sr-only">{t.title}: </span>{text}</button>
            : <span className="block text-[15px] font-medium">{text}</span>}
        </span>
        {home ? null : <span className="run pointer-events-none absolute bottom-[23px] -ml-9" style={{ left: `${at}%` }}>{runner}</span>}
      </div>
      <span aria-hidden="true" className="finish h-[calc(100%+2px)]" />
      <span className="flex h-full items-end justify-center bg-sunk pb-3.5">{home ? runner : null}</span>
    </li>
  );
}

/** The agents that have a task here, for small places. */
export const Runners = ({ state, tasks, onPick }: { state: State; tasks: Task[]; onPick: (t: Task) => void }) => (
  <ul>
    {tasks.map((t) => (
      <li key={t.id} className="flex items-center gap-3 border-t border-line py-1.5">
        <Badge agent={state.agents.find((a) => a.id === t.agent)} pose={pose(state, t)} zoom={1} className="!size-6 !text-xs !rounded" />
        <button type="button" className="min-h-11 min-w-0 flex-1 text-left leading-snug [overflow-wrap:anywhere] hover:underline" onClick={() => onPick(t)}>{t.title}<span className="block text-sm text-mute">{shout(state, t, (id) => onTrack(state).findIndex((x) => x.id === id) + 1).text}</span></button>
      </li>
    ))}
  </ul>
);
