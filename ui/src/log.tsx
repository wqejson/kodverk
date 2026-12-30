import { memo, useEffect, useLayoutEffect, useRef, useState } from "react";
import { Button } from "@/components/button";
import { Drawer } from "@/components/drawer";
import { Switch } from "@/components/switch";
import { type Event, type LogOf, type State, get, outText, useAction } from "./api";
import { Close, Dot, More, Step, Trouble } from "./parts";
import { Character, Manager, taskPose } from "./pixels";
import { sentence } from "./words";

const SHOWN = 300, MORE = 1000; // Steps that are drawn at first, and with each press.

const Row = memo(({ event: e, heading }: { event: Event; heading: string }) => (
  <div>
    {heading ? <h3 className="mt-6 mb-2 text-lg leading-tight [overflow-wrap:anywhere]">{heading}</h3> : null}
    <Step event={e} />
    {e.output ? <More label="Show the whole output" text={e.output} /> : null}
  </div>
));

/** A log that grows. Only new steps are fetched, except for one agent's log, which is put together from many. */
function useLog(id: string, steps: number) {
  const [events, setEvents] = useState<Event[] | null>(null);
  const log = useRef({ id: "", events: [] as Event[], busy: false, again: false });
  useEffect(() => { log.current = { id, events: [], busy: false, again: false }; setEvents(null); }, [id]);
  useEffect(() => {
    const mine = log.current;
    if (!id) return;
    const whole = id.startsWith("agent=");
    const pull = async () => {
      if (mine.busy) { mine.again = true; return; }
      mine.busy = true;
      try {
        const found = await get(`log?${id}${whole ? "" : `&after=${mine.events.length}`}`);
        if (log.current === mine) {
          mine.events = Array.isArray(found) ? found : [...mine.events.slice(0, found.from), ...found.steps];
          setEvents(mine.events);
        }
        if (whole) await new Promise((done) => setTimeout(done, 2000));
      } catch { /* The next step tries again. */ }
      mine.busy = false;
      if (mine.again && log.current === mine) { mine.again = false; pull(); }
    };
    pull();
  }, [id, steps]);
  return events;
}

export function FullLog({ state, of, onClose }: { state: State; of: LogOf | null; onClose: () => void }) {
  const shown = useRef(of);
  if (of) shown.current = of; // Keep the content while the panel slides out.
  const now = shown.current;
  const id = of ? new URLSearchParams("agent" in of ? { agent: of.agent } : "task" in of ? { task: of.task } : { plan: of.plan }).toString() : "";
  const one = now && "task" in now ? state.tasks.find((t) => t.id === now.task) : undefined;
  const turn = now && "plan" in now ? state.goal.turns.find((t) => t.id === now.plan) : undefined;
  const agent = state.agents.find((a) => a.id === (now && "agent" in now ? now.agent : one?.agent));
  const [thinking, setThinking] = useState(true);
  const { run, busy, error } = useAction();
  const box = useRef<HTMLDivElement>(null);
  const steps = one?.steps ?? turn?.steps ?? state.tasks.reduce((n, t) => n + t.steps, 0);

  const events = useLog(id, steps);
  const [start, setStart] = useState<number | null>(null);
  const held = useRef(0); // How far the view was from the end, while earlier steps are added above it.
  useEffect(() => setStart(null), [id]);
  useEffect(() => { if (events && start === null) setStart(Math.max(0, events.length - SHOWN)); }, [events, start]);
  useLayoutEffect(() => {
    const el = box.current;
    if (el && held.current) el.scrollTop = el.scrollHeight - held.current;
    held.current = 0;
  }, [start]);
  const first = useRef(true);
  useEffect(() => { first.current = true; }, [id]);
  useEffect(() => {
    const el = box.current;
    if (!el || !events || start === null) return;
    // Follow new lines unless the person scrolled up to read.
    if (first.current || el.scrollHeight - el.scrollTop - el.clientHeight < 260) el.scrollTop = el.scrollHeight;
    first.current = false;
  }, [events, start === null]); // eslint-disable-line

  const task = one ?? (!now || !("agent" in now) ? undefined : state.tasks.find((t) => t.id === (agent ? state.busy[agent.id] : "")) ?? state.tasks.find((t) => t.agent === agent?.id && ["stopped", "closed", "failed", "limit"].includes(t.state)));
  const halted = !!task && ["stopped", "closed", "failed", "limit"].includes(task.state);
  const title = !now ? "" : "task" in now ? now.title : "plan" in now ? "How the manager planned this" : `Everything ${agent?.name ?? "this agent"} did`;
  const working = task?.state === "working";
  const rows = (start === null ? [] : events ?? []).map((e, i) => ({ e, i })).slice(start ?? 0).filter(({ e }) => thinking || e.kind !== "thinking");
  return (
    <Drawer open={!!of} onOpenChange={(open) => open || onClose()} ariaLabel={title} className="w-full max-w-[min(720px,100vw)] !rounded-none">
      <div className="track">
        <div className="flex items-end gap-4 px-[22px] pt-4">
          {now && "plan" in now ? <Manager pose={turn?.state === "planning" ? "plan" : "wait"} zoom={4} className="max-sm:hidden" /> : agent ? <Character agent={agent} pose={working ? "work" : taskPose(state, task)} zoom={4} className="max-sm:hidden" /> : null}
          <div className="min-w-0 flex-1 self-center pb-4">
            <h2 className="text-[34px] [overflow-wrap:anywhere]">{title}</h2>
            {now && "plan" in now ? null : <span className="mt-1.5 flex items-center gap-2 text-soft">
              {agent ? <Dot client={agent.client} live={working} /> : null}
              {one ? sentence(state, one) : now && "task" in now ? "You discarded this task" : task ? `${working ? "Working" : "Stopped"} on ${task.title}` : agent && state.blocked[agent.client] ? outText(state, agent.client) : "Free"}
            </span>}
          </div>
          <div className="self-start pt-1"><Close onClick={onClose} /></div>
        </div>
      </div>
      <div className="border-b border-line px-[22px] py-1"><Switch checked={thinking} onCheckedChange={setThinking} label="Show its thinking" className="min-h-11 font-semibold [&_label]:text-base" /></div>
      <div ref={box} tabIndex={0} role="log" aria-label={title} className="min-h-0 flex-1 overflow-y-auto overscroll-contain px-[22px] pt-1 pb-[18px]">
        {events && start === 0 && !rows.length ? <p className="my-[18px] text-soft">{working ? "It is opening its own copy of the project. Its first step shows up here." : "Nothing has happened here yet. Each step shows up as soon as the work starts."}</p> : null}
        {start ? <Button variant="outline" className="my-3" onClick={() => { held.current = box.current ? box.current.scrollHeight - box.current.scrollTop : 0; setStart(Math.max(0, start - MORE)); }}>Show {Math.min(start, MORE)} earlier {start === 1 ? "step" : "steps"}</Button> : null}
        {rows.map(({ e, i }, n) => <Row key={i} event={e} heading={now && "agent" in now && (!n || rows[n - 1].e.task !== e.task) ? e.title ?? "" : ""} />)}
      </div>
      <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2 border-t border-line px-[22px] py-2.5">
        <Trouble error={error} />
        <span className="flex-1 basis-[260px] text-sm text-mute">{thinking && events?.length && !events.some((e) => e.kind === "thinking") ? turn ? "The manager shared no thinking for this." : "It shared no thinking, which is normal for easy tasks. For more, raise Thinking on the Agents page." : "Thinking is a summary from the model, not every word."}</span>
        {working ? <Button variant="outline" disabled={!!busy} onClick={() => run("stop", { task: task?.id })}>Stop this agent</Button> : null}
        {task && halted ? <Button disabled={!!busy} onClick={() => run("resume", { task: task.id })}>Continue</Button> : null}
      </div>
    </Drawer>
  );
}
