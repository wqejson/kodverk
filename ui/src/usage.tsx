import { useEffect, useRef, useState } from "react";
import { Button } from "@/components/button";
import { Checkbox } from "@/components/checkbox";
import { type Client, type Limit, PLAN, list, type State, clientColor, moment, useAction } from "./api";
import { Badge, Dot, Head, Trouble } from "./parts";
import { Character, limitPose, useCharacters } from "./pixels";

export function Usage({ state }: { state: State }) {
  const { run, error } = useAction();
  const [level, setLevel] = useState("");
  const { alerts } = state;
  useEffect(() => { if (alerts.unread) run("settings", { read: true }); }, [alerts.unread, run]);
  const number = Number(level);
  const bad = !(Number.isInteger(number) && number > 0 && number < 100) || alerts.levels.includes(number);
  const save = (values: object) => run("settings", values);
  const known = (["codex", "claude"] as Client[]).map((c) => ({ c, limit: live(state.limits[c]?.five_hour), out: !!state.blocked[c] }));
  const out = known.filter((x) => x.out).map((x) => PLAN[x.c]), high = known.filter((x) => !x.out && (x.limit?.used ?? 0) >= 75).map((x) => PLAN[x.c]);
  const title = out.length === 2 ? "Both plans are out of limit" : out.length ? `${out[0]} is out of limit` : high.length ? `${list(high)} ${high.length === 1 ? "is" : "are"} close to the limit`
    : known.every((x) => x.limit) ? "Both plans have room left" : known.some((x) => x.limit) ? `${PLAN[known.find((x) => x.limit)!.c]} has room left` : "No limits known yet";
  const marks = [...alerts.levels].sort((a, b) => a - b);
  return (
    <section className="flex flex-col">
      <Head title={title}>The thick line is the 5-hour limit, the thin one is the week. The finish line is where a plan stops.<Trouble error={error} /></Head>
      <section aria-label="Limits" tabIndex={0} className="track overflow-x-auto focus-visible:-outline-offset-3">
        <div className="min-w-[820px] pb-5">
          <div aria-hidden="true" className="grid h-10 grid-cols-[200px_minmax(0,1fr)_26px_200px] items-center text-sm text-soft">
            <span /><span className="relative h-5">{marks.map((m, i) => (i && m - marks[i - 1] < 9 ? null : <span key={m} className="absolute -translate-x-1/2 whitespace-nowrap" style={{ left: `${m}%` }}>{marks.length > 4 ? `${m}%` : `Alert at ${m}%`}</span>))}</span><span /><span className="pl-5 font-semibold text-ink">Limit</span>
          </div>
          {(["codex", "claude"] as Client[]).map((c) => <Course key={c} state={state} client={c} marks={marks} />)}
        </div>
      </section>
      <div className="w grid grid-cols-[repeat(auto-fit,minmax(min(100%,340px),1fr))] items-start gap-x-14 gap-y-10 pt-9 pb-12">
        <Users state={state} />
        <Week state={state} />
        <section aria-label="Alerts" className="flex min-w-0 flex-col gap-4">
          <h2>Tell me when a plan reaches</h2>
          <div className="flex flex-wrap gap-2">
            {alerts.shown.map((v) => {
              const on = alerts.levels.includes(v);
              return <Button key={v} variant={on ? "primary" : "outline"} className="!px-3.5" aria-pressed={on} onClick={() => save({ levels: on ? alerts.levels.filter((x) => x !== v) : [...alerts.levels, v] })}>{v}%</Button>;
            })}
          </div>
          <form className="flex flex-wrap items-center gap-2.5" onSubmit={(e) => { e.preventDefault(); if (!bad) { save({ levels: [...alerts.levels, number], shown: [...alerts.shown, number] }); setLevel(""); } }}>
            <label htmlFor="level">Another level, in %</label>
            <input id="level" type="number" inputMode="numeric" autoComplete="off" min={1} max={99} value={level} onChange={(e) => setLevel(e.target.value)} className="w-[88px]" />
            <Button type="submit" variant="outline" disabled={bad}>Add</Button>
          </form>
          <div className="flex flex-col">
            <Checkbox className="min-h-11" checked={alerts.app} onCheckedChange={(app) => save({ app })} label="Show it in Kodverk" />
            <Checkbox className="min-h-11" checked={alerts.mac} onCheckedChange={(mac) => save({ mac })} label="Send a Mac notification" />
            <Checkbox className="min-h-11" checked={alerts.weekly} onCheckedChange={(weekly) => save({ weekly })} label="Alert on the weekly limit too" />
          </div>
          <div><Button variant="outline" onClick={() => run("test-alert")}>Show me a test alert</Button></div>
        </section>
        <section aria-label="Recent alerts" className="min-w-0">
          <h2 className="mb-3">Recent alerts</h2>
          {alerts.recent.length ? alerts.recent.slice(0, 10).map((x) => (
            <div key={x.id} className="flex justify-between gap-4 border-t border-line py-3"><span className="min-w-0">{x.text}</span><span className="shrink-0 text-mute">{moment(x.at)}</span></div>
          )) : <p className="text-soft">Alerts show up here when a plan reaches one of your levels.</p>}
        </section>
      </div>
    </section>
  );
}

/** A limit that has reset since it was read says nothing any more. */
const live = (limit?: Limit) => (limit && !(limit.resets != null && limit.resets * 1000 < Date.now()) ? limit : undefined);

/** Who used the 5-hour windows, as far as Kodverk saw it. */
function Users({ state }: { state: State }) {
  const rows = (["codex", "claude"] as Client[]).flatMap((client) => {
    const now = live(state.limits[client]?.five_hour);
    const people = Object.entries(now?.by ?? {}).map(([id, used]) => ({ key: id, client, agent: state.agents.find((a) => a.id === id), name: state.agents.find((a) => a.id === id)?.name ?? "A deleted agent", used: Math.min(used, now?.used ?? 0) })).filter((p) => p.used >= 0.5);
    const rest = (now?.used ?? 0) - people.reduce((n, p) => n + p.used, 0);
    return people.length && rest >= 1 ? [...people, { key: `${client}-rest`, client, agent: undefined, name: `Other work on ${PLAN[client]}`, used: rest }] : people;
  });
  if (!rows.length) return null;
  return (
    <section aria-label="Who used the 5-hour limit" className="min-w-0">
      <h2>Who used the 5 hours</h2>
      <p className="mt-1 mb-3 text-sm text-mute">An estimate. The plans only report a total.</p>
      <ul className="border-b border-line">
        {rows.map((p) => (
          <li key={p.key} className="grid min-h-14 grid-cols-[48px_minmax(0,1.2fr)_minmax(0,1fr)_44px] items-center gap-3 border-t border-line py-1">
            {p.agent ? <Badge agent={p.agent} className="justify-self-center" /> : <span className="grid place-items-center"><Dot client={p.client} /></span>}
            <span className="leading-tight [overflow-wrap:anywhere]">{p.name}{p.agent ? <span className="block text-sm text-mute">{PLAN[p.client]}</span> : null}</span>
            <span aria-hidden="true" className="h-2.5 bg-deep"><span className="block h-full" style={{ width: `${p.used}%`, background: clientColor(p.client) }} /></span>
            <span className="text-right">{Math.round(p.used)}%</span>
          </li>
        ))}
      </ul>
    </section>
  );
}

function Week({ state }: { state: State }) {
  const of = (c: Client) => state.limits[c]?.weekly?.days ?? {};
  const days = [...new Set([...Object.keys(of("codex")), ...Object.keys(of("claude"))])].sort().slice(-7);
  if (!days.length) return null;
  const most = Math.max(...days.flatMap((d) => [of("codex")[d] ?? 0, of("claude")[d] ?? 0]), 1);
  const name = new Intl.DateTimeFormat(undefined, { weekday: "short" });
  return (
    <section aria-label="Weekly limit used per day" className="min-w-0">
      <h2>This week, day by day</h2>
      <p className="mt-1 mb-3 flex flex-wrap items-center gap-x-2 text-sm text-mute">Share of the weekly limit, while Kodverk was open. <span className="flex items-center gap-1.5"><Dot client="codex" />Codex</span> <span className="flex items-center gap-1.5"><Dot client="claude" />Claude</span></p>
      <ul className="grid gap-3 border-t border-line pt-4" style={{ gridTemplateColumns: `repeat(${Math.max(days.length, 4)}, minmax(0, 1fr))` }}>
        {days.map((d) => (
          <li key={d} className="text-center text-sm">
            <span aria-hidden="true" className="flex h-32 items-end gap-1">
              {(["codex", "claude"] as Client[]).map((c) => <span key={c} className="flex flex-1 flex-col items-center text-[13px] text-soft">{of(c)[d] >= 0.5 ? Math.round(of(c)[d]) : ""}<span className="w-full" style={{ height: Math.max(of(c)[d] ? 2 : 0, ((of(c)[d] ?? 0) / most) * 100), background: clientColor(c) }} /></span>)}
            </span>
            <span className="mt-1 block text-mute">{name.format(new Date(`${d}T12:00`))}</span>
            <span className="sr-only">Codex {Math.round(of("codex")[d] ?? 0)}%, Claude {Math.round(of("claude")[d] ?? 0)}%</span>
          </li>
        ))}
      </ul>
    </section>
  );
}

/** A plan's lane: how far both limits are used, up to the finish line where the plan stops. */
function Course({ state, client, marks }: { state: State; client: Client; marks: number[] }) {
  const five = state.limits[client]?.five_hour, week = state.limits[client]?.weekly;
  const now = live(five), long = live(week);
  const out = !!state.blocked[client] || state.signed_out.includes(client);
  const characters = useCharacters();
  const before = useRef(now?.used ?? 0);
  const [reset, setReset] = useState(false);
  useEffect(() => {
    if (!now) return;
    if (now.used < before.current - 20) setReset(true);
    before.current = now.used;
  }, [now?.used]); // eslint-disable-line
  useEffect(() => {
    if (!reset) return;
    const timer = window.setTimeout(() => setReset(false), 1200);
    return () => clearTimeout(timer);
  }, [reset]);
  const used = Math.min(now?.used ?? 0, 100), left = used > 70;
  const color = clientColor(client);
  const text = (name: string, limit: Limit | undefined, fresh: Limit | undefined) => (
    <span className="block"><b className="font-semibold">{name}: {fresh ? `${Math.round(fresh.used)}%` : "not known yet"}</b>
      <span className="block text-soft">{fresh ? (fresh.resets ? `resets ${moment(fresh.resets)}` : "") : limit?.resets ? `reset ${moment(limit.resets)}` : ""}</span></span>
  );
  return (
    <section aria-label={PLAN[client]} className="grid min-h-[150px] grid-cols-[200px_minmax(0,1fr)_26px_200px] items-center border-t-2 border-line last:border-b-2">
      <div className="pl-[clamp(16px,3.4vw,48px)]"><h2>{PLAN[client]}</h2><p className="mt-1 text-sm text-soft">{state.signed_out.includes(client) ? "Not signed in" : out ? "Out of limit" : five ? `Read at ${moment(five.seen)}` : "Not known yet"}</p></div>
      <div aria-hidden="true" className="relative h-full">
        {marks.map((m) => <span key={m} className="absolute inset-y-0 w-0.5 bg-mark/70" style={{ left: `${m}%` }} />)}
        <span className="run absolute bottom-[34px] left-0 h-3" style={{ width: `${used}%`, background: color }} />
        <span className="run absolute bottom-4 left-0 h-[5px] opacity-75" style={{ width: `${Math.min(long?.used ?? 0, 100)}%`, background: color }} />
        {now ? <>
          <span className="run absolute bottom-[45px]" style={{ left: `clamp(0px, ${used}% - 48px, 100% - 96px)` }}><Character client={client} pose={limitPose(used, out)} once={reset ? "done" : undefined} zoom={4} /></span>
          <span className="big run absolute top-6 bg-(--track) px-2 text-[44px]" style={left ? { right: `max(${100 - used}% + ${characters ? 54 : 6}px, ${characters ? 100 : 6}px)` } : { left: `calc(${used}% + ${characters ? 54 : 6}px)` }}>{Math.round(now.used)}%</span>
        </> : null}
      </div>
      <span aria-hidden="true" className="finish h-full" />
      <div className="flex flex-col gap-1.5 px-5 text-sm">{text("5 hours", five, now)}{text("Week", week, long)}</div>
    </section>
  );
}
