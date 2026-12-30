import { useEffect, useState } from "react";
import { Button } from "@/components/button";
import { Checkbox } from "@/components/checkbox";
import { PLAN, type Skill, type State, count, get, go, modelName, useAction, useText } from "./api";
import { Badge, Confirm, Empty, Field, Head, ListItem, Quiet, Trouble } from "./parts";

type Show = "all" | "used" | "unused" | (string & {}); // Or the id of an agent.

/** Every word must be somewhere in the skill's name, use or source. */
export const matches = (s: Skill, query: string) => {
  const text = `${s.name} ${s.when} ${s.id} ${s.source}`.toLowerCase();
  return query.toLowerCase().split(/\s+/).every((word) => text.includes(word));
};

export function Skills({ state, id }: { state: State; id: string }) {
  const { run, busy, error } = useAction();
  const [importing, setImporting] = useState(false);
  const [link, setLink] = useState("");
  const [picked, setShow] = useState<Show>("all");
  const [query, setQuery] = useState("");
  const all = [...state.skills].sort((a, b) => a.name.localeCompare(b.name));
  const many = all.length > 8; // A short library needs no filters.
  const show = !many ? "all" : ["all", "used", "unused"].includes(picked) || state.agents.some((a) => a.id === picked) ? picked : "all";
  const owners = (s: Skill) => state.agents.filter((a) => a.skills.includes(s.id));
  const under = (kind: Show) => all.filter((s) => kind === "all" || (kind === "used" ? owners(s).length > 0 : kind === "unused" ? !owners(s).length : owners(s).some((a) => a.id === kind)));
  const listed = many ? under(show).filter((s) => matches(s, query)) : all;
  // The open skill stays open when its last agent is unticked, also when it leaves the list by that.
  const skill = all.find((s) => s.id === id) ?? all[0];
  const choose = (kind: Show) => {
    setShow(kind);
    const next = under(kind).filter((s) => matches(s, query));
    if (next.length && !next.includes(skill)) go("skills", next[0].id);
  };
  const everything = () => { setShow("all"); setQuery(""); };
  const create = async () => {
    const made = await run("skill", { name: "New skill", when: "", body: "" });
    if (made) { everything(); go("skills", made.id); }
  };
  const bring = async () => {
    const made = await run("import-skill", { link });
    if (made) { setImporting(false); setLink(""); everything(); go("skills", made.id); }
  };
  return (
    <section className="flex flex-col">
      <Head title="Skills library" actions={<><Button variant="outline" aria-expanded={importing} onClick={() => setImporting(!importing)}>Import from GitHub</Button><Button onClick={create}>New skill</Button></>}>Instructions an agent gets with every new task. They count towards your limit, so give each agent only the ones its work needs.</Head>
      <div className="w flex flex-col gap-5 pb-12">
      {importing ? (
        <form className="enter flex flex-col gap-2.5 rounded-[10px] bg-sunk px-5 py-[18px]" onSubmit={(e) => { e.preventDefault(); bring(); }}>
          <label htmlFor="skill-link" className="font-semibold">Link to the skill’s folder on GitHub</label>
          <div className="flex flex-wrap gap-2.5">
            <input id="skill-link" type="url" autoComplete="off" spellCheck={false} value={link} onChange={(e) => setLink(e.target.value)} placeholder="https://github.com/owner/repo/tree/main/skills/name…" className="min-w-0 flex-1 basis-[280px]" />
            <Button type="submit" disabled={!link.trim() || !!busy}>{busy === "import-skill" ? "Importing…" : "Import skill"}</Button>
          </div>
          <span className="text-sm text-soft">Only its instructions are copied. Read them before you give the skill to an agent, because the agent will follow them.</span>
        </form>
      ) : null}
      <Trouble error={error} />
      {skill ? (
        <div className="split items-start">
          <div className="flex min-w-0 flex-col gap-3 min-[900px]:sticky min-[900px]:top-[calc(var(--head)+16px)] min-[900px]:max-h-[calc(100vh-var(--head)-32px)]">
            {many ? <><input type="search" autoComplete="off" spellCheck={false} aria-label="Find a skill" placeholder="Find a skill…" value={query} onChange={(e) => setQuery(e.target.value)}
              onKeyDown={(e) => { if (e.key === "Enter" && listed.length) go("skills", listed[0].id); }} className="w-full" />
            <div role="group" aria-label="Show" className="flex rounded-lg bg-sunk p-[3px]">
              {([["all", "All"], ["used", "Used"], ["unused", "Not used"]] as const).map(([kind, label]) => (
                <button key={kind} type="button" aria-pressed={show === kind} onClick={() => choose(kind)}
                  className={`min-h-11 flex-auto rounded-md px-2 text-[15px] font-semibold whitespace-nowrap transition-colors ${show === kind ? "bg-deep" : "text-soft hover:bg-deep"}`}>
                  {label} <span className="font-normal text-mute">{under(kind).length}</span>
                </button>
              ))}
            </div>
            <select aria-label="Skills of one agent" className="w-full" value={state.agents.some((a) => a.id === show) ? show : ""} onChange={(e) => choose(e.target.value || "all")}>
              <option value="">Any agent</option>
              {state.agents.map((a) => <option key={a.id} value={a.id}>{a.name} ({under(a.id).length})</option>)}
            </select></> : null}
            <p role="status" className="sr-only">{count(listed.length, "skill")}</p>
            {listed.length ? (
              <div className="-mr-2 flex min-h-0 flex-col gap-0.5 overflow-y-auto overscroll-contain pr-2 max-[899px]:max-h-[44vh]">
                {listed.map((s) => (
                  <ListItem key={s.id} on={s === skill} onClick={() => go("skills", s.id)} className="min-h-[52px] shrink-0 py-1.5 leading-snug focus-visible:-outline-offset-3">
                    <span className="min-w-0"><span className="block [overflow-wrap:anywhere]">{s.name}</span>
                      <span className={`block truncate text-sm font-normal ${owners(s).length ? "text-soft" : "text-mute"}`}>{owners(s).map((a) => a.name).join(", ") || "Not used by any agent"}</span></span>
                  </ListItem>
                ))}
              </div>
            ) : (
              <div className="flex flex-col items-start text-soft">
                <p>{query.trim() ? `No skill here matches “${query.trim()}”.` : show === "unused" ? "Every skill has an agent." : show === "used" ? "No agent has a skill yet." : "This agent has no skills."}</p>
                <Quiet className="-ml-2.5" onClick={everything}>Show all skills</Quiet>
              </div>
            )}
          </div>
          <Editor key={skill.id} state={state} skill={skill} />
        </div>
      ) : <Empty>No skills yet. A skill is a set of instructions an agent follows, like your rules for Dockerfiles. Create one or import one from GitHub, then give it to an agent.</Empty>}
      </div>
    </section>
  );
}

function Editor({ state, skill: s }: { state: State; skill: Skill }) {
  const { run, error } = useAction();
  const save = (values: Partial<Skill> & { agents?: string[] }) => run("skill", { id: s.id, name: s.name, when: s.when, ...(s.body === undefined ? {} : { body: s.body }), ...values });
  // Servers from before this page still send the text with every update.
  const [loaded, setLoaded] = useState<string | undefined>(s.body);
  useEffect(() => {
    if (s.body !== undefined) return setLoaded(s.body);
    let current = true;
    get(`skill?id=${encodeURIComponent(s.id)}`).then((found) => current && setLoaded(found.body), () => {});
    return () => { current = false; };
  }, [s.id, s.mark, s.body]);
  const name = useText(s.name, (name) => save({ name }));
  const when = useText(s.when, (when) => save({ when }));
  const body = useText(loaded ?? "", (body) => save({ body }));
  const owners = state.agents.filter((a) => a.skills.includes(s.id)).map((a) => a.id);
  return (
    <section aria-label="Edit skill" className="flex min-w-0 flex-col gap-6">
      {s.source ? <p className="rounded-[10px] bg-sunk px-4 py-3 [overflow-wrap:anywhere]">Imported from {s.source}. Your changes stay in this project.</p> : null}
      <Trouble error={error} />
      <div className="grid grid-cols-[repeat(auto-fit,minmax(min(100%,300px),1fr))] gap-6">
      <Field label="Name">{(id) => <input id={id} autoComplete="off" className="w-full" {...name} />}</Field>
      <Field label="Use it when">{(id) => <input id={id} autoComplete="off" className="w-full" placeholder="For example: a task changes a Dockerfile…" {...when} />}</Field>
      </div>
      <Field label="Instructions">{(id) => <textarea id={id} rows={12} disabled={loaded === undefined} spellCheck={false} className="code w-full !text-sm leading-relaxed" placeholder="Write the steps and rules the agent must follow…" {...body} />}</Field>
      <div className="flex flex-col gap-2.5">
        <h3>Agents that have it</h3>
        <div className="grid grid-cols-[repeat(auto-fit,minmax(min(100%,280px),1fr))] gap-x-6">
          {state.agents.map((a) => (
            <div key={a.id} className="flex items-center gap-2 border-t border-line"><Badge agent={a} className="shrink-0" /><Checkbox checked={owners.includes(a.id)} label={a.name} description={`${PLAN[a.client]}, ${modelName(state, a)}`} className="min-h-[60px] flex-1 py-3"
              onCheckedChange={(on) => save({ agents: on ? [...owners, a.id] : owners.filter((x) => x !== a.id) })} /></div>
          ))}
        </div>
      </div>
      <div className="flex flex-wrap items-center justify-between gap-x-5 gap-y-2.5">
        <span className="code text-mute [overflow-wrap:anywhere]">{s.path}</span>
        <Confirm label="Delete this skill" sure="Yes, delete it" onConfirm={async () => { if (await run("remove-skill", { id: s.id })) go("skills"); }} />
      </div>
    </section>
  );
}
