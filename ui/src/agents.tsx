import { useState } from "react";
import { Button } from "@/components/button";
import { Checkbox } from "@/components/checkbox";
import { Switch } from "@/components/switch";
import { type Agent, type Client, type LogOf, PLAN, type Skill, type State, count, go, list, useAction, useText } from "./api";
import { agentPose, asking, needsYou, showCharacters, useCharacters } from "./pixels";
import { Badge, Confirm, Dot, Field, Head, ManagerSelect, Quiet, Trouble, options } from "./parts";
import { matches } from "./skills";

const PERMS = [["edit", "Edit the files in its task"], ["checks", "Run the checks in its task"], ["network", "Reach package sites and look things up online"], ["browser", "Open its own pages in a browser, with a temporary profile"]];
const flip = (all: string[], one: string) => (all.includes(one) ? all.filter((x) => x !== one) : [...all, one]);

export function Agents({ state, id, onLog }: { state: State; id: string; onLog: (of: LogOf) => void }) {
  const { run, error } = useAction();
  const characters = useCharacters();
  const agent = state.agents.find((a) => a.id === id) ?? state.agents[0];
  const create = async () => {
    const made = await run("agent", { name: "New agent" });
    if (made) go("agents", made.id);
  };
  const on = state.agents.filter((a) => a.on);
  const plans = (["codex", "claude"] as Client[]).map((c) => ({ c, n: on.filter((a) => a.client === c).length })).filter((x) => x.n).map((x) => `${x.n} on ${PLAN[x.c]}`);
  const word = (a: Agent) => !a.on ? "off" : asking(state, a) ? "asks you" : state.busy[a.id] ? "working" : state.signed_out.includes(a.client) ? "signed out" : state.blocked[a.client] ? "out of limit" : needsYou(state, a) ? "needs you" : "no task";
  return (
    <section className="flex flex-col">
      <Head title="Your team" actions={<Button onClick={create}>New agent</Button>}>
        {count(on.length, "agent")} on duty, {list(plans)}. The manager picks who gets each task.
        <Trouble error={error} />
      </Head>
      <section aria-label="Pick an agent" className="track">
        <ul className="w grid grid-cols-[repeat(auto-fill,minmax(min(100%,236px),1fr))] gap-x-3">
          {state.agents.map((a) => (
            <li key={a.id}>
              <button type="button" aria-pressed={a === agent} onClick={() => go("agents", a.id)}
                className={`flex h-full w-full items-end gap-2 border-b-[6px] pt-3 pr-2 text-left transition-colors focus-visible:-outline-offset-3 ${characters ? "" : "pl-3"} ${a === agent ? "border-mark bg-deep" : "border-transparent hover:bg-sunk"} ${a.on ? "" : "opacity-60"}`}>
                <Badge agent={a} pose={agentPose(state, a)} zoom={4} className={characters ? "max-sm:-ml-2" : "mb-4"} />
                <span className="min-w-0 pb-4"><span className="block leading-tight font-semibold [overflow-wrap:anywhere]">{a.name}</span><span className="mt-1 flex items-center gap-[7px] text-sm text-soft"><Dot client={a.client} />{PLAN[a.client]}, {word(a)}</span></span>
              </button>
            </li>
          ))}
        </ul>
      </section>
      {agent ? <Editor key={agent.id} state={state} agent={agent} onLog={() => onLog({ agent: agent.id })} /> : null}
      <section aria-label="For the whole team" className="border-t border-line">
        <div className="w pt-8 pb-12">
          <h2>For the whole team</h2>
          <div className="mt-5 grid grid-cols-[repeat(auto-fit,minmax(min(100%,300px),1fr))] gap-x-12 gap-y-7">
            <div className="flex flex-col gap-2">
              <Field label="Manager that splits your goal">{(field) => <ManagerSelect id={field} state={state} className="w-full" />}</Field>
              {state.setup.notion?.[state.manager.client].state === "on" ? (
                <Checkbox checked={state.manager.notion !== false} onCheckedChange={() => run("settings", { manager: { ...state.manager, notion: state.manager.notion === false } })}
                  label="Manager can read Notion" className="min-h-11" />
              ) : null}
            </div>
            {state.reviewer ? <Reviews state={state} /> : null}
            <div className="flex flex-col gap-2">
              {state.free === undefined ? null : (
                <div>
                  <Switch checked={state.free} onCheckedChange={(on) => run("allow-all", { on })} label="Allow all this session" className="min-h-11 font-semibold [&_label]:text-base" />
                  <p className="text-sm text-mute">Agents don’t ask for permission until you close Kodverk.</p>
                </div>
              )}
              <Switch checked={characters} onCheckedChange={showCharacters} label="Show characters" className="min-h-11 font-semibold [&_label]:text-base" />
            </div>
          </div>
        </div>
      </section>
    </section>
  );
}

/** Finished work is read by the plan that did not make it. */
function Reviews({ state }: { state: State }) {
  const { run, error } = useAction();
  const wanted = state.reviewer!;
  return (
    <div className="flex flex-col gap-2">
      <Switch checked={wanted.on} onCheckedChange={(on) => run("settings", { reviewer: { on } })} label="Review each other's work" className="min-h-11 font-semibold [&_label]:text-base" />
      <p className="text-sm text-mute">Claude reads what Codex made, and Codex what Claude made, before you see it. Each review uses some of the reading plan’s limit.</p>
      {wanted.on ? (["codex", "claude"] as Client[]).map((c) => (
        <Field key={c} label={`${c === "codex" ? "Claude" : "Codex"}’s work is read by`}>
          {(id) => (
            <select id={id} className="w-full" value={wanted[c]} onChange={(e) => run("settings", { reviewer: { [c]: e.target.value } })}>
              <option value="">{PLAN[c]}, default model</option>
              {options(state, c, wanted[c]).map((m) => <option key={m.id} value={m.id}>{m.name}</option>)}
            </select>
          )}
        </Field>
      )) : null}
      <Trouble error={error} />
    </div>
  );
}

function Editor({ state, agent: a, onLog }: { state: State; agent: Agent; onLog: () => void }) {
  const { run, error } = useAction();
  const save = (values: Partial<Agent>) => run("agent", { id: a.id, ...values });
  const name = useText(a.name, (name) => save({ name }));
  const job = useText(a.job, (job) => save({ job }));
  const only = !state.agents.some((x) => x.id !== a.id && x.on);
  return (
    <section aria-label="Edit agent" className="w enter min-w-0 pt-7 pb-10">
      <div className="flex flex-wrap items-center justify-between gap-x-6 gap-y-3 pb-6">
        <h2 className="min-w-0 text-[40px] [overflow-wrap:anywhere]">{a.name}</h2>
        <div className="flex flex-wrap items-center gap-x-6 gap-y-2">
          <Switch checked={a.on} disabled={a.on && only} onCheckedChange={(on) => save({ on })} label="Can be given work" className="min-h-11 font-semibold [&_label]:text-base" />
          <Button variant="outline" onClick={onLog}>Everything it did in this project</Button>
        </div>
      </div>
      <div className="flex flex-col gap-6">
        <Trouble error={error} />
        <div className="flex flex-wrap gap-x-6 gap-y-[18px]">
          <div className="min-w-0 flex-1 basis-[280px]"><Field label="Name">{(id) => <input id={id} autoComplete="off" className="w-full" {...name} />}</Field></div>
          <div className="flex flex-col gap-2">
            <span className="font-semibold">Made from</span>
            <div role="group" aria-label="Made from" className="flex rounded-lg bg-sunk p-[3px]">
              {(["claude", "codex"] as Client[]).map((c) => (
                <button key={c} type="button" aria-pressed={a.client === c} onClick={() => a.client === c || save({ client: c })}
                  className={`min-h-11 rounded-md px-[18px] font-semibold transition-colors ${a.client === c ? "text-white" : "hover:bg-deep"}`} style={a.client === c ? { background: c === "codex" ? "#3560c9" : "#b2521f" } : undefined}>
                  {c === "claude" ? "Claude" : "GPT (Codex)"}
                </button>
              ))}
            </div>
          </div>
        </div>
        <Field label="What it is responsible for">
          {(id) => <textarea id={id} rows={3} className="w-full" placeholder="For example: owns Docker, Terraform and anything that touches servers. Never changes app code…" {...job} />}
        </Field>
        <div className="flex flex-wrap gap-x-6 gap-y-[18px]">
          <div className="min-w-0 flex-1 basis-[220px]">
            <Field label="Model" hint={state.models[a.client].length ? undefined : `${PLAN[a.client]} has not listed its models yet.`}>
              {(id) => (
                <select id={id} className="w-full" value={a.model} onChange={(e) => save({ model: e.target.value })}>
                  <option value="">{PLAN[a.client]}’s default model</option>
                  {options(state, a.client, a.model).map((m) => <option key={m.id} value={m.id}>{m.name}</option>)}
                </select>
              )}
            </Field>
          </div>
          <div className="min-w-0 flex-1 basis-[220px]">
            <Field label="Thinking" hint="More thinking uses more of your limit and puts more in the log.">
              {(id) => (
                <select id={id} className="w-full" value={a.effort ?? ""} onChange={(e) => save({ effort: e.target.value })}>
                  <option value="">{PLAN[a.client]}’s own setting</option>
                  <option value="low">Low</option>
                  <option value="medium">Medium</option>
                  <option value="high">High</option>
                </select>
              )}
            </Field>
          </div>
        </div>
        <div className="grid grid-cols-[repeat(auto-fit,minmax(min(100%,340px),1fr))] gap-x-14 gap-y-6">
        <div className="flex flex-col gap-1">
          <div className="flex flex-wrap items-center justify-between gap-x-4"><h3>Skills</h3><Quiet onClick={() => go("skills")}>Edit the skills library</Quiet></div>
          {state.skills.length ? <SkillPicks skills={state.skills} has={a.skills} onFlip={(id) => save({ skills: flip(a.skills, id) })} /> : <p className="text-soft">Your library is empty. A skill is a set of instructions an agent follows, like your rules for Dockerfiles.</p>}
        </div>
        <div className="flex flex-col">
          <h3 className="flex min-h-11 items-center">Without asking you, it can</h3>
          {PERMS.map(([key, label]) => <Checkbox key={key} checked={a.perms.includes(key)} onCheckedChange={() => save({ perms: flip(a.perms, key) })} label={label} className="min-h-11" />)}
          <p className="mt-1.5 max-w-[68ch] text-sm text-mute">Commands run in a sandbox. For anything outside it, the agent asks you first, unless you allow all this session.</p>
        {state.setup.notion ? (
          <div className="mt-3 flex flex-col">
            <h3 className="sr-only">Notion</h3>
            <Checkbox checked={a.perms.includes("notion")} onCheckedChange={() => save({ perms: flip(a.perms, "notion") })} label="Use Notion" className="min-h-11" />
            {a.perms.includes("notion") && ["off", "waiting", "unknown"].includes(state.setup.notion[a.client].state) ? (
              <p className="flex flex-wrap items-center gap-x-2 text-soft">Notion is not connected to {PLAN[a.client]} yet. <Quiet onClick={() => go("setup")}>Connect Notion</Quiet></p>
            ) : <p className="max-w-[68ch] text-sm text-mute">It reads pages without asking and asks you before it changes one. Pages it reads count towards your limit.</p>}
          </div>
        ) : null}
        </div>
        </div>
        <div className="flex flex-wrap items-end gap-x-6 gap-y-4"><div className="min-w-0 flex-1 basis-[280px]"><Field label="When its plan runs out of limit">
          {(id) => (
            <select id={id} className="w-full" value={a.backup} onChange={(e) => save({ backup: e.target.value })}>
              <option value="">Stop and ask me</option>
              {state.agents.filter((x) => x.id !== a.id && (x.client !== a.client || x.id === a.backup)).map((x) => <option key={x.id} value={x.id}>Hand the task to {x.name}</option>)}
            </select>
          )}
        </Field></div>
        <Confirm label="Delete this agent" sure={`Yes, delete ${a.name}`} disabled={only} onConfirm={async () => { if (await run("remove-agent", { id: a.id })) go("agents"); }} /></div>
      </div>
    </section>
  );
}

const FEW = 8;

/** An agent's skills. In a long library only its own stand here, and a search adds others. */
function SkillPicks({ skills, has, onFlip }: { skills: Skill[]; has: string[]; onFlip: (id: string) => void }) {
  const [listed, setListed] = useState(has); // One that was just taken away stays, so a wrong press is easy to undo.
  const [query, setQuery] = useState("");
  const row = (s: Skill) => (
    <Checkbox key={s.id} checked={has.includes(s.id)} onCheckedChange={() => { setListed((old) => (old.includes(s.id) ? old : [...old, s.id])); onFlip(s.id); }} label={s.name}
      description={s.when || "No description yet"} className="min-h-[52px] border-t border-line py-3" />
  );
  if (skills.length <= FEW) return <div className="flex flex-col">{skills.map(row)}</div>;
  const own = skills.filter((s) => has.includes(s.id) || listed.includes(s.id));
  const found = query.trim() ? skills.filter((s) => !own.includes(s) && matches(s, query)) : [];
  return (
    <div className="flex flex-col gap-2">
      {own.length ? <div className="flex flex-col">{own.map(row)}</div> : <p className="text-soft">It has no skills yet.</p>}
      <input type="search" autoComplete="off" spellCheck={false} aria-label="Find a skill to add" placeholder={`Find one of ${skills.length - own.length} more to add…`} value={query} onChange={(e) => setQuery(e.target.value)} className="w-full" />
      {query.trim() ? found.length ? <div className="flex flex-col">{found.slice(0, FEW).map(row)}{found.length > FEW ? <p className="border-t border-line pt-3 text-sm text-mute">{found.length - FEW} more. Type more to narrow it down.</p> : null}</div>
        : <p className="text-soft">No other skill matches “{query.trim()}”.</p> : null}
    </div>
  );
}
