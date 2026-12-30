import { Fragment, useEffect, useState } from "react";
import { Button } from "@/components/button";
import { type LogOf, PLAN, type Problem, type State, type Task, count, get, go, tokens, useAction } from "./api";
import { Character, useBecame } from "./pixels";
import { AttachButton, Pictures, Unsent, paste, useFiles } from "./files";
import { Ideas } from "./memory";
import { advice, isMinor, left as stillOpen, verdict } from "./words";
import { Confirm, Empty, Head, Icon, Quiet, Trouble } from "./parts";
import { Runners } from "./track";

type Row = ["@", number, number, string] | ["+" | "-" | " ", number | null, number | null, string];
interface FileChange { file: string; adds: number; dels: number; rows: Row[]; note: string; cut?: boolean }

/** Where a problem is. Reviewers write a path, often with a line: src/app.py:12. */
function spot(p: Problem) {
  const [, file, line] = /^(.*?)(?:(?::|, line |#L)(\d+)(?:\D.*)?)?$/.exec(p.file.trim()) ?? ["", p.file, ""];
  return { file, line: Number(line) || 0 };
}

/** A problem at its line. The same one stands above the changes with a link to here. */
function Remark({ problem: p, by, id }: { problem: Problem; by: string; id: string }) {
  const minor = isMinor(p);
  return (
    <div role="note" id={id} tabIndex={-1} className="sticky scroll-mt-32 left-14 my-2 ml-14 w-fit max-w-[min(640px,calc(100cqw-72px))] rounded-lg px-4 py-3 font-sans text-[15px] leading-normal whitespace-normal [overflow-wrap:anywhere] max-sm:left-4 max-sm:ml-4 max-sm:max-w-[calc(100cqw-32px)] bg-deep">
      <b className="font-semibold">{minor ? `Minor, says ${by}.` : `Must fix, says ${by}.`}</b> {p.problem} {p.fix}
    </div>
  );
}

type Note = { p: Problem; file: string; line: number; id: string };

/** The problems in one list, so nobody has to look for them in the changes. */
function Problems({ notes, files, by, past }: { notes: Note[]; files: FileChange[] | null; by: string; past: boolean }) {
  const show = (id: string) => {
    const at = document.getElementById(id), box = at?.closest("details");
    if (box) box.open = true;
    at?.scrollIntoView({ block: "center" });
    at?.focus({ preventScroll: true });
  };
  return (
    <ul aria-label={`What ${by} found`} className="flex flex-col gap-2.5">
      {notes.map(({ p, file, line, id }) => (
        <li key={id} className={`rounded-lg px-4 py-3 [overflow-wrap:anywhere] ${isMinor(p) || past ? "bg-deep" : "alert"}`}>
          <p><b className="font-semibold">{isMinor(p) ? `Minor, says ${by}.` : `Must fix, says ${by}.`}</b> {p.problem} {p.fix}</p>
          {!file ? <p className="mt-1 text-sm">This is about the whole task, not a line of code.</p>
            : files?.some((f) => f.file === file) ? <button type="button" onClick={() => show(id)} className="-mb-2 min-h-11 text-left text-sm font-medium underline underline-offset-2">Show {line ? `line ${line} of ` : ""}{file}</button>
            : <p className="mt-1 text-sm">In {file}{line ? `, line ${line}` : ""}, which this task did not change.</p>}
        </li>
      ))}
    </ul>
  );
}

function useChanges(task: Task) {
  const [files, setFiles] = useState<FileChange[] | null>(null);
  const [failed, setFailed] = useState("");
  const version = `${task.state}-${task.steps}`;
  useEffect(() => {
    let current = true;
    setFailed("");
    get(`diff?task=${task.id}`).then((found) => current && setFiles(found), (problem) => current && setFailed(problem.message));
    return () => { current = false; };
  }, [task.id, version]);
  return { files, failed };
}

function Changes({ files, failed, notes, by }: ReturnType<typeof useChanges> & { notes: Note[]; by: string }) {
  return (
    <div className="flex flex-col gap-3.5">
      {failed ? <p role="alert" className="rounded-[10px] bg-del-bg px-4 py-2.5 text-del">Could not read the changes. {failed}</p>
        : !files ? <p className="text-mute">Reading the changes…</p>
        : files.length ? files.map((f, i) => <Change key={f.file} file={f} open={i < 4 || notes.some((x) => x.file === f.file)} by={by} notes={notes.filter((x) => x.file === f.file)} />)
        : <p className="text-soft">This task changed no files.</p>}
    </div>
  );
}

function Change({ file: f, open, notes, by }: { file: FileChange; open: boolean; notes: Note[]; by: string }) {
  // Each remark stands under its line, or above the file when that line is not shown.
  const shown = new Set(f.rows.map((r) => (r[0] === "+" || r[0] === " " ? r[2] : null)));
  const at = (line: number | null) => notes.filter((n) => line && n.line === line).map((n) => <Remark key={n.id} id={n.id} problem={n.p} by={by} />);
  return (
    <details open={open} className="group @container overflow-hidden rounded-[10px] bg-sunk">
      <summary className="flex min-h-11 cursor-pointer list-none flex-wrap items-center gap-x-3.5 px-4 py-2.5 focus-visible:-outline-offset-3 [&::-webkit-details-marker]:hidden">
        <Icon name="down" className="-rotate-90 text-mute transition-transform group-open:rotate-0" />
        <h3 className="code min-w-0 flex-1 text-sm font-medium [overflow-wrap:anywhere]">{f.file}{f.note ? <span className="font-normal text-mute"> {f.note}</span> : null}</h3>
        <span className="text-sm">{f.adds || !f.dels ? <span className="text-ok">{count(f.adds, "line")} added</span> : null}{f.adds && f.dels ? ", " : ""}{f.dels ? <span className="text-del">{f.dels} removed</span> : null}</span>
      </summary>
      {notes.filter((n) => !shown.has(n.line)).map((n) => <Remark key={n.id} id={n.id} problem={n.p} by={by} />)}
      {f.rows.length ? (
        <div tabIndex={0} role="group" aria-label={`Changed lines in ${f.file}`} className="code overflow-x-auto border-t border-line py-2 focus-visible:-outline-offset-3">
          <div className="min-w-max">
            {f.rows.map((r, i) => r[0] === "@" ? (
              <div key={i} className={`px-5 text-mute ${i ? "mt-2 border-t border-line pt-2 pb-1" : r[3] ? "pb-1" : "hidden"}`}>{r[3] || "…"}</div>
            ) : (
              <Fragment key={i}>
                <div className={`flex leading-[1.75] whitespace-pre ${r[0] === "+" ? "bg-add-bg" : r[0] === "-" ? "bg-del-bg" : "text-soft"}`}>
                  <span aria-hidden="true" className="w-12 shrink-0 pr-3 text-right text-mute select-none">{r[2] ?? r[1]}</span>
                  <span className="pr-5">{r[0]} {r[3]}</span>
                </div>
                {r[0] === "-" ? null : at(r[2])}
              </Fragment>
            ))}
          </div>
        </div>
      ) : null}
      {f.cut ? <p className="px-5 pb-3 text-sm text-mute">The rest of this file is too long to show here.</p> : null}
    </details>
  );
}

/** What the other plan's model thinks of the work, in one line. The problems themselves stand at their lines. */
function opinion(t: Task) {
  const r = t.review;
  if (!r) return null;
  const name = PLAN[r.client], found = r.problems.length, minor = r.problems.filter(isMinor).length;
  const what = [found - minor ? count(found - minor, "problem") : "", minor ? count(minor, "minor point") : ""].filter(Boolean).join(" and ") || "no problems";
  return { icon: r.state === "ok" ? "result" : r.state === "problems" ? "failed" : "note", color: r.state === "ok" ? "text-ok" : r.state === "problems" ? "text-del" : "text-mute",
    text: r.state !== "skipped" ? `${name} read the changes and found ${what}` : found ? `${name} found ${what}, and could not check the fixes` : `Not reviewed by ${name}` };
}

const Line = ({ icon, color, children }: { icon: string; color: string; children: React.ReactNode }) => <li className="flex items-start gap-3 border-b border-line py-2.5"><Icon name={icon} className={`mt-1 ${color}`} /><div className="min-w-0 flex-1 [overflow-wrap:anywhere]">{children}</div></li>;

function Detail({ state, task: t, others, onLog }: { state: State; task: Task; others: Task[]; onLog: (of: LogOf) => void }) {
  const { run, busy, error, clear } = useAction();
  const [asking, setAsking] = useState(false);
  const [note, setNote] = useState("");
  const attached = useFiles(`review:${state.folder}:${t.id}`);
  const [asked, setAsked] = useState(false);
  const worker = state.agents.find((a) => a.id === t.agent);
  const who = worker?.name ?? "the agent";
  const cheer = useBecame(t.state === "merged");
  const [sure, setSure] = useState(false);
  const left = stillOpen(t), say = advice(t), fix = say.kind === "fix", yours = say.kind === "yours", hold = fix || yours;
  const changes = useChanges(t);
  const by = t.review ? PLAN[t.review.client] : "";
  const notes: Note[] = (t.review?.problems ?? []).map((p, i) => ({ p, id: `problem-${i}`, ...spot(p) })).sort((a, b) => Number(isMinor(a.p)) - Number(isMinor(b.p)));
  const people = [...new Set(t.spans.map((s) => s.name))];
  const failed = t.results.some((r) => !r.ok);
  const unrun = failed && t.results.every((r) => r.ok || r.missing);
  const open = t.state === "review";
  useEffect(() => { clear(); }, [t.steps]); // eslint-disable-line
  const merge = (anyway = false) => {
    // Stay on this task afterwards, so a second click can never merge the next one.
    go("review", t.id);
    return run("merge", { task: t.id, anyway });
  };
  const next = state.tasks.find((x) => x.state === "review");
  const send = async () => {
    if (await run("send-back", { task: t.id, note, files: attached.ids })) { attached.clear(); go("board", t.id); }
  };
  const heard = opinion(t);
  const fixIt = async () => { if (await run("send-back", { task: t.id, note: say.note })) go("board", t.id); };
  return (
    <>
      <section aria-label="What to do next" className="track">
        <div className="w flex flex-wrap items-end gap-x-7 gap-y-4 pt-6">
          <Character agent={worker} client={t.spans[t.spans.length - 1]?.client} pose={open ? (asking ? "wait" : "show") : "wait"} once={cheer ? "done" : undefined} zoom={6} className="max-md:hidden" />
          <div className="min-w-0 flex-1 basis-[min(100%,420px)] pb-6 [overflow-wrap:anywhere]">
            <p className="mb-1.5 text-soft">{t.title}, by {people.length ? people.join(", then ") : who}</p>
            <h1>{verdict(t)}</h1>
            <p className="mt-2.5 max-w-[68ch]">{open ? <>{say.why} {t.review && t.review.state !== "skipped" && !yours ? t.review.summary : ""}</> : t.nothing ? "This task changed no files." : <>The changes are in {t.base}{t.merged ? <>, as <span className="code">{t.merged.slice(0, 7)}</span></> : null}.</>}</p>
          </div>
          {open ? (
            <div className="flex flex-col gap-2.5 pb-7 max-sm:w-full sm:max-w-[460px]">
              {fix ? <Button variant="signal" size="lg" disabled={!!busy} onClick={fixIt}>Ask {who} to fix it</Button>
                : failed || yours ? null : <Button variant="signal" size="lg" disabled={!!busy} onClick={() => merge()}>{busy === "merge" ? "Merging…" : t.nothing ? "Mark as done" : `Merge into ${t.base}`}</Button>}
              <div className="flex flex-wrap gap-2.5">
                <Button variant="outline" aria-expanded={asking} onClick={() => setAsking(!asking)}>Ask for changes</Button>
                {failed || hold ? <Confirm label={unrun && !hold ? "Merge without this check" : t.nothing ? "Mark as done anyway" : "Merge anyway"} sure={t.nothing ? "Yes, mark as done" : `Yes, merge into ${t.base}`} disabled={!!busy} onAsk={setSure} onConfirm={() => merge(failed)} /> : null}
                <Confirm label="Discard" sure="Yes, discard this task" disabled={!!busy} onConfirm={() => run("discard", { task: t.id })} />
              </div>
              {say.note && !fix && t.stuck !== "unchanged" ? <Button variant="outline" disabled={!!busy} onClick={fixIt}>Ask {who} to fix {t.review?.problems.length === 1 ? "the minor point" : "the minor points"}</Button> : null}
            </div>
          ) : (
            <div className="pb-7">{next ? <Button variant="signal" size="lg" onClick={() => go("review", next.id)}>Review the next task</Button> : <Button variant="outline" onClick={() => go("goal")}>Back to the goal</Button>}</div>
          )}
        </div>
        <div aria-hidden="true" className="finish flat" />
      </section>
      <div className="w flex flex-col gap-4 pt-6 empty:hidden">
        <Trouble error={error}>
          {error?.conflict ? <Button variant="outline" className="border-del bg-transparent text-del" onClick={async () => { if (await run("fix-conflict", { task: t.id })) go("board", t.id); }}>Ask {who} to fix it</Button> : null}
        </Trouble>
        {sure && open ? (
          <div role="status" className="enter flex max-w-[72ch] flex-col gap-1.5 rounded-[10px] bg-sunk p-4 [overflow-wrap:anywhere]">
            <p className="font-medium">{unrun && !hold ? "A check could not run" : "This task is not finished"}</p>
            {left ? <p className="whitespace-pre-wrap">Missing: {left}</p> : null}
            <p>{unrun && !hold ? "Merge only if you looked at the changes yourself." : yours ? "Merge only if you looked at it yourself and it is fine." : `${say.why} To get it fixed, keep it and use Ask ${who} to fix it.`}</p>
          </div>
        ) : null}
        {asking && open ? (
          <div className="enter flex flex-col gap-2.5 rounded-[10px] bg-sunk p-4">
            <label htmlFor="note" className="font-medium">What should {who} change?</label>
            <textarea id="note" rows={2} value={note} autoFocus onChange={(e) => { setNote(e.target.value); setAsked(true); }} placeholder="For example: keep 5 backups, not 3…" onPaste={paste(attached.add)} className="w-full" />
            <Unsent of={attached} />
            <div className="flex items-center gap-1"><Button disabled={!note.trim() || !asked || !!busy || !!attached.coming} onClick={send}>Send back to {who}</Button><AttachButton add={attached.add} /></div>
          </div>
        ) : null}
      </div>
      <div className="split end w items-start pt-8 pb-12">
        <section aria-label="What to look at" className="flex min-w-0 flex-col gap-3.5">
          <div className="flex flex-wrap items-center justify-between gap-x-4"><h2>{open ? "What to look at" : "What changed"}</h2><Quiet className="-mr-2.5 max-sm:-ml-2.5" onClick={() => onLog({ task: t.id, title: t.title })}>See how it was done</Quiet></div>
          {notes.length ? <Problems notes={notes} files={changes.files} by={by} past={!open} /> : null}
          {t.summary ? <p className="max-w-[72ch] whitespace-pre-wrap [overflow-wrap:anywhere]">{t.summary}</p> : null}
          {left ? <p className="max-w-[72ch] whitespace-pre-wrap [overflow-wrap:anywhere]"><span className="font-semibold">Still open:</span> {left}</p> : null}
          {t.pictures?.length ? <Pictures files={t.pictures} by={people[people.length - 1] ?? who} /> : null}
          <Changes {...changes} notes={notes} by={by} />
        </section>
        <aside className="flex min-w-0 flex-col gap-8">
          <section aria-label="Checks">
            <h2>Checks</h2>
            <ul className="mt-2">
              {heard ? <Line icon={heard.icon} color={heard.color}>{heard.text}{t.review?.state === "skipped" ? <span className="block text-sm text-mute">{t.review.summary}</span> : null}{t.review?.fixed ? <span className="block text-sm text-mute">{who} already worked on {count(t.review.fixed, "problem")} from an earlier round.</span> : null}</Line> : null}
              {t.results.map((r) => (
                <Line key={r.command} icon={r.ok ? "result" : r.missing ? "note" : "failed"} color={r.ok ? "text-ok" : r.missing ? "text-mute" : "text-del"}>
                  <span className="code">{r.command}</span> {r.ok ? "passed" : r.missing ? null : <span className="text-del">failed</span>}
                  {r.missing ? <span className="block text-sm">Couldn't run this check, because {r.missing} is not installed or not on the PATH. It says nothing about the work.</span> : null}
                  {!r.ok && !r.missing && r.tail ? <pre tabIndex={0} className="code mt-1.5 max-h-60 overflow-auto rounded-lg bg-sunk p-3 whitespace-pre-wrap">{r.tail}</pre> : null}
                </Line>
              ))}
              {t.results.length ? null : <Line icon="note" color="text-mute">No checks were set for this task</Line>}
              <Line icon="result" color="text-ok">{t.files.length ? "Changed only the files in its task" : "Changed no files"}</Line>
              {people.length > 1 ? <Line icon="handover" color="text-mute">Started by {people[0]}, finished by {t.spans[t.spans.length - 1].name}</Line> : null}
            </ul>
          </section>
          {others.length ? <section aria-label="Also on the track"><h2>Also on the track</h2><div className="mt-2 border-b border-line"><Runners state={state} tasks={others} onPick={(x) => go(["review", "merged"].includes(x.state) ? "review" : "board", x.id)} /></div></section> : null}
          <p className="text-sm text-mute">
            {tokens(t.tokens?.work) ? `The work used ${tokens(t.tokens?.work)}. ` : ""}{tokens(t.tokens?.review) ? `Its reviews used ${tokens(t.tokens?.review)}. ` : ""}
            {open && !t.nothing ? "Merging happens on this Mac. Nothing is pushed to GitHub." : ""}
          </p>
        </aside>
      </div>
      <Ideas ideas={state.memory?.ideas.filter((n) => n.task === t.id)} className="w pb-12" />
    </>
  );
}

export function Review({ state, id, onLog }: { state: State; id: string; onLog: (of: LogOf) => void }) {
  const finished = state.tasks.filter((t) => t.state === "review" || t.state === "merged").sort((a, b) => Number(b.state === "review") - Number(a.state === "review"));
  const task = finished.find((t) => t.id === id) ?? finished[0];
  if (!task) return (
    <section>
      <Head title="Nothing to review right now" />
      <div aria-hidden="true" className="finish flat" />
      <div className="w py-9"><Empty action={<Button onClick={() => go("board")}>Open the board</Button>}>Changes show up here when an agent reaches the finish line. You read them, and only you merge them.</Empty></div>
    </section>
  );
  const others = [...finished, ...state.tasks.filter((t) => !finished.includes(t))].filter((t) => t !== task);
  return <section key={task.id} className="flex flex-col"><Detail state={state} task={task} others={others} onLog={onLog} /></section>;
}
