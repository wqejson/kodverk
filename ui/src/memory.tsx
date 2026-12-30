import { useState } from "react";
import { Button } from "@/components/button";
import { type Idea, type Note, type State, useAction, useText } from "./api";
import { Confirm, Empty, Head, Quiet, Trouble } from "./parts";
import { Manager } from "./pixels";

const FEW = 3;

/** Suggested notes, wherever they came up. Nothing is remembered until the person keeps it. */
export function Ideas({ ideas, from, className = "w pt-6" }: { ideas?: Idea[]; className?: string; from?: (idea: Idea) => string }) {
  const { run, busy, error } = useAction();
  const [all, setAll] = useState(false);
  if (!ideas?.length) return null;
  // Where the person is deciding about something else, this stays a side note.
  if (!from) return (
    <div className={className}>
      <section aria-label="Suggested notes" className="enter rounded-[10px] bg-sunk px-5 pt-4 pb-2">
        <h3>Worth remembering?</h3>
        <p className="text-sm text-soft">What you keep goes into the project’s memory. The manager reads it for every goal.</p>
        <ul className="mt-2">{ideas.map((n) => <Suggestion key={n.id} idea={n} />)}</ul>
      </section>
    </div>
  );
  const shown = all ? ideas : ideas.slice(-FEW);
  const drop = async () => { for (const n of ideas) if (!(await run("remove-note", { id: n.id }))) break; };
  return (
    <section aria-label="Suggested notes" className="track enter">
      <div className="w flex items-start gap-7 pt-5 pb-3">
        <Manager pose="plan" zoom={4} className="max-md:hidden" />
        <div className="min-w-0 flex-1">
          <h2>Worth remembering?</h2>
          <p className="mt-1.5 text-soft">What you keep goes into the project’s memory. The manager reads it for every goal, so keep only what most of your work needs.</p>
          <ul className="mt-3">{[...shown].reverse().map((n) => <Suggestion key={n.id} idea={n} from={from(n)} />)}</ul>
          {ideas.length > 1 ? (
            <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2 border-t border-line pt-2">
              {ideas.length > FEW ? <Quiet className="-ml-2.5" aria-expanded={all} onClick={() => setAll(!all)}>{all ? "Show only the newest" : `Show ${ideas.length - FEW} more`}</Quiet> : <span />}
              <Confirm label={`No thanks to all ${ideas.length}`} sure={`Yes, drop all ${ideas.length}`} keep="Keep deciding" disabled={!!busy} onConfirm={drop} className="border-transparent px-3 font-medium" />
              <Trouble error={error} />
            </div>
          ) : null}
        </div>
      </div>
    </section>
  );
}

/** Agents mark names from the code with backticks. */
const Words = ({ text }: { text: string }) => <>{text.split(/`([^`]+)`/).map((part, i) => (i % 2 ? <span key={i} className="code">{part}</span> : part))}</>;

function Suggestion({ idea: n, from }: { idea: Idea; from?: string }) {
  const { run, busy, error } = useAction();
  return (
    <li className="flex flex-wrap items-center gap-x-4 gap-y-1 border-t border-line py-2">
      <span className="min-w-0 flex-1 basis-64 [overflow-wrap:anywhere]"><Words text={n.text} />{from ? <span className="block text-sm text-mute">{from}</span> : null}</span>
      <span className="flex items-center gap-1">
        <Button variant="outline" disabled={!!busy} aria-label={`Keep: ${n.text}`} onClick={() => run("note", { id: n.id, text: n.text })}>Keep</Button>
        <Quiet disabled={!!busy} aria-label={`No thanks: ${n.text}`} onClick={() => run("remove-note", { id: n.id })}>No thanks</Quiet>
      </span>
      <Trouble error={error} />
    </li>
  );
}

function Line({ note }: { note: Note }) {
  const { run, busy, error } = useAction();
  const text = useText(note.text, (text) => run("note", { id: note.id, text }));
  return (
    <li className="flex flex-wrap items-start gap-x-3 gap-y-1 border-t border-line py-2.5">
      <textarea {...text} aria-label="Note" rows={1} className="-ml-[11px] min-w-0 flex-1 basis-72 resize-none [field-sizing:content] !border-transparent !bg-transparent !px-2.5 hover:!border-edge" />
      <Confirm label="Delete" className="border-transparent px-3 font-medium text-mute hover:text-ink" sure="Yes, delete it" disabled={!!busy} onConfirm={() => run("remove-note", { id: note.id })} />
      <Trouble error={error} />
    </li>
  );
}

export function Memory({ state }: { state: State }) {
  const { run, busy, error } = useAction();
  const [text, setText] = useState("");
  const { memory } = state;
  if (!memory) return <div className="w py-9"><Empty>Memory needs a restart. When no agent is working, press Ctrl-C in Kodverk’s terminal window and run “kodverk ui” again.</Empty></div>;
  const used = Math.round((memory.notes.reduce((n, x) => n + x.text.length, 0) / memory.page) * 100);
  const title = (id?: string) => state.tasks.find((t) => t.id === id)?.title;
  const add = async () => { if (await run("note", { text })) setText(""); };
  return (
    <section className="flex flex-col">
      <Head title="What the team remembers">Short notes about {state.project}. The manager reads them for every goal and tells each agent only what its task needs. Agents and the manager suggest notes, you decide.</Head>
      <Ideas ideas={memory.ideas} from={(n) => (n.task ? (title(n.task) ? `From the task “${title(n.task)}”` : "From an agent’s work") : "From what you wrote to the manager")} />
      <div className="w grid grid-cols-1 gap-x-14 gap-y-10 border-t border-line pt-8 pb-12 min-[900px]:grid-cols-[minmax(0,1.9fr)_minmax(0,1fr)]">
        <section aria-label="Notes" className="min-w-0">
          <div className="flex flex-wrap items-baseline justify-between gap-x-4 pb-3"><h2>Notes</h2>{memory.notes.length ? <span className="text-sm text-mute">{used}% of the page used</span> : null}</div>
          {memory.notes.length ? <ul className="border-b border-line">{memory.notes.map((n) => <Line key={n.id} note={n} />)}</ul>
            : <Empty>Nothing yet. To start, ask the manager on the Goal page: “Read this project and suggest notes worth remembering.”</Empty>}
        </section>
        <form className="flex flex-col items-start gap-3" onSubmit={(e) => { e.preventDefault(); add(); }}>
          <h2><label htmlFor="new-note">Add a note</label></h2>
          <textarea id="new-note" rows={3} maxLength={300} value={text} onChange={(e) => setText(e.target.value)} placeholder="For example: dates are always day first…" className="w-full" />
          <Button type="submit" disabled={!text.trim() || !!busy}>Add note</Button>
          <Trouble error={error} />
        </form>
      </div>
    </section>
  );
}
