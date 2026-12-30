import { AnimatePresence, motion } from "motion/react";
import { type ReactNode, useId, useRef, useState } from "react";
import { Button } from "@/components/button";
import { useFocusTrap } from "@/lib/hooks/use-focus-trap";
import { useScrollLock } from "@/lib/scroll-lock";
import { Character, type Pose, type Zoom, useCharacters } from "./pixels";
import { type Agent, type Client, type Event, PLAN, clientColor, clock, type Problem, type State, modelName, outText, usable, useAction } from "./api";

const PATHS: Record<string, string> = {
  thinking: "M5.6 10.4a4 4 0 1 1 4.8 0c-.5.4-.8 1-.8 1.6H6.400c0-.6-.3-1.200-.8-1.600zM6.600 14.200h2.800",
  read: "M4 2h5l3 3v9H4zM9 2v3h3M6 8.500h4M6 11h4",
  changed: "M3 13l.6-2.600L11 3l2 2-7.400 7.400zM9.500 4.500l2 2",
  ran: "M2.500 3h11v10h-11zM5 6l2 2-2 2M8.500 10H11",
  result: "M3.500 8.500l3 3 6-7",
  failed: "M4 4l8 8M12 4l-8 8",
  used: "M7 3a4 4 0 1 0 0 8 4 4 0 0 0 0-8zM10 10l3.500 3.500",
  handover: "M3 8h9.500M9 4.500L12.500 8 9 11.500",
  you: "M3 3h10v8H7.500L4.500 13.500V11H3z",
  attach: "M13 7.500L8 12.500a3 3 0 0 1-4.300-4.300l5.300-5.300a2 2 0 0 1 2.900 2.900L6.700 11a1 1 0 0 1-1.500-1.500L9.800 5",
  close: "M3 3l10 10M13 3L3 13",
  down: "M4 6l4 4 4-4",
  lock: "M4 7h8v6H4zM5.500 7V5a2.500 2.500 0 0 1 5 0v2",
  note: "M8 7v4M8 4.500v.5M8 2a6 6 0 1 0 0 12A6 6 0 0 0 8 2z",
};
PATHS.said = PATHS.you;
PATHS.raw = PATHS.note;
PATHS.error = PATHS.failed;

export function Icon({ name, className = "" }: { name: string; className?: string }) {
  return (
    <svg width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true" className={`shrink-0 ${className}`}>
      <path d={PATHS[name] ?? PATHS.note} />
    </svg>
  );
}

/** Who an agent is: its character, or its first letter when characters are off. */
export function Badge({ agent, pose = "wait", once, delay, zoom = 2, className = "" }: { agent?: Agent; pose?: Pose; once?: Pose; delay?: number; zoom?: Zoom; className?: string }) {
  if (useCharacters() && agent) return <Character agent={agent} pose={pose} once={once} delay={delay} zoom={zoom} className={className} />;
  // White text needs the light theme's colours, in both themes.
  const color = { codex: "#3560c9", claude: "#b2521f", none: "#636363" }[agent?.client ?? "none"];
  return (
    <span aria-hidden="true" className={`grid size-10 shrink-0 place-items-center rounded-lg text-lg font-semibold text-white ${className}`} style={{ background: color }}>
      {agent?.name.trim()[0]?.toUpperCase() ?? "?"}
    </span>
  );
}

/** The colour of a plan. The plan's name always stands beside it. */
export const Dot = ({ client, live = false }: { client?: Client; live?: boolean }) => <span aria-hidden="true" className={`inline-block size-[9px] shrink-0 rounded-full ${live ? "live" : ""}`} style={{ background: clientColor(client) }} />;

/** The top of a screen: what is going on in one line, and what can be done about it. */
export function Head({ title, children, actions }: { title: ReactNode; children?: ReactNode; actions?: ReactNode }) {
  return (
    <div className="w flex flex-wrap items-center gap-x-6 gap-y-4 pt-7 pb-6">
      <div className="min-w-0 flex-1 basis-[min(100%,420px)]">
        <h1 className="[overflow-wrap:anywhere]">{title}</h1>
        {children ? <div className="mt-2.5 max-w-[72ch] text-soft [overflow-wrap:anywhere]">{children}</div> : null}
      </div>
      {actions ? <div className="flex flex-wrap gap-2.5">{actions}</div> : null}
    </div>
  );
}

const SPOKEN: Record<string, string> = { thinking: "Thought", said: "Said", read: "Read", ran: "Ran", result: "Result", error: "Error", handover: "Handover", note: "Note", you: "You asked", used: "Used", raw: "Output" };
const CODE = ["read", "ran", "changed"];

/** One line of an agent's work. All of it is untrusted text. */
export function Step({ event, short = false }: { event: Event; short?: boolean }) {
  if (event.kind === "told") return <More label="What it was told" text={event.text} />;
  const label = event.kind === "changed" ? (event.how ?? "Edit") : event.by === "relay" && event.kind === "ran" ? "Check" : SPOKEN[event.kind] ?? "Step";
  // An agent's own commands often fail harmlessly and it carries on. Only a check or a real stop is red.
  const bad = event.kind === "error" || (event.ok === false && (event.kind !== "result" || event.by === "relay"));
  const text = short && event.text.length > 280 ? `${event.text.slice(0, 280)}…` : event.text;
  const quiet = event.kind === "thinking" || event.kind === "raw" || event.blocked;
  return (
    <div className="enter grid grid-cols-[auto_minmax(0,1fr)] gap-x-3 border-t border-line py-2 text-[15px]">
      <time dateTime={event.at} className="min-w-[42px] text-sm leading-6 text-mute">{clock(event.at, short)}</time>
      <div className={`min-w-0 ${short ? "" : "sm:grid sm:grid-cols-[84px_minmax(0,1fr)] sm:gap-x-3"}`}>
        <span className={`font-semibold ${bad ? "text-del" : ""}`}>{label}</span>{" "}
        <span className={`whitespace-pre-wrap [overflow-wrap:anywhere] ${CODE.includes(event.kind) ? "code" : ""} ${bad ? "text-del" : quiet ? "text-mute" : ""}`}>{text}</span>
        {event.ok === false && event.kind === "ran" ? <span className="sr-only"> It failed.</span> : null}
      </div>
    </div>
  );
}

/** Long text that stays folded until someone wants it. */
export function More({ label, text }: { label: string; text: string }) {
  return (
    <details className="pb-1.5 text-[15px]">
      <summary className="flex min-h-8 w-fit cursor-pointer items-center gap-3 rounded-lg pr-2.5 font-medium underline underline-offset-2 hover:decoration-2">{label}</summary>
      <pre tabIndex={0} className="code mt-1.5 max-h-[50vh] overflow-auto rounded-[10px] bg-sunk p-3 whitespace-pre-wrap [overflow-wrap:anywhere]">{text}</pre>
    </details>
  );
}

export function Trouble({ error, children }: { error: Problem | null; children?: ReactNode }) {
  if (!error) return null;
  return (
    <div role="alert" className="enter flex flex-wrap items-center gap-x-4 gap-y-2 rounded-[10px] bg-del-bg px-4 py-2.5 text-del">
      <span className="min-w-0 flex-1 basis-60 [overflow-wrap:anywhere]">{error.message}</span>
      {children}
    </div>
  );
}

/** A yellow band across the page. Yellow always means that something is for the person. */
export function Notice({ children, actions }: { children: ReactNode; actions: ReactNode }) {
  return (
    <div role="status" className="alert enter w flex flex-wrap items-center gap-x-5 gap-y-2 py-3">
      <span className="min-w-0 flex-1 basis-60 font-medium [overflow-wrap:anywhere]">{children}</span>
      <span className="flex flex-wrap gap-2.5">{actions}</span>
    </div>
  );
}
export function Quiet({ className = "", ...rest }: React.ComponentProps<"button">) {
  return <button type="button" className={`min-h-11 rounded-lg px-2.5 font-medium underline underline-offset-2 hover:decoration-2 disabled:opacity-55 ${className}`} {...rest} />;
}

export function Empty({ children, action }: { children: ReactNode; action?: ReactNode }) {
  return (
    <div className="flex flex-col items-start gap-5 text-soft">
      <span className="max-w-[60ch]">{children}</span>
      {action}
    </div>
  );
}

export function Field({ label, hint, children }: { label: string; hint?: string; children: (id: string) => ReactNode }) {
  const id = useId();
  return (
    <div className="flex flex-col gap-2">
      <label htmlFor={id} className="font-semibold">{label}</label>
      {children(id)}
      {hint ? <span className="text-sm text-soft">{hint}</span> : null}
    </div>
  );
}

/** A second press confirms. The button says what will happen. */
export function Confirm({ label, sure, keep = "Keep it", onConfirm, onAsk, disabled, className }: { className?: string; label: string; sure: string; keep?: string; onConfirm: () => void; onAsk?: (asked: boolean) => void; disabled?: boolean }) {
  const [asked, set] = useState(false);
  const setAsked = (value: boolean) => { set(value); onAsk?.(value); };
  return (
    <span className="flex flex-wrap gap-2.5">
      {/* First, so the second click of a double click keeps things as they are. */}
      {asked ? <Button variant="outline" onClick={() => setAsked(false)}>{keep}</Button> : null}
      <Button variant="outline" className={className} disabled={disabled} onClick={() => (asked ? (setAsked(false), onConfirm()) : setAsked(true))}>
        {asked ? sure : label}
      </Button>
    </span>
  );
}

export function ListItem({ on, onClick, children, className = "min-h-16 py-2" }: { on: boolean; onClick: () => void; children: ReactNode; className?: string }) {
  return (
    <button type="button" aria-pressed={on} onClick={onClick} className={`flex w-full items-center gap-3 rounded-lg px-3.5 text-left font-semibold transition-colors hover:bg-sunk ${on ? "bg-sunk" : ""} ${className}`}>
      {children}
    </button>
  );
}

/** One dialog for choosing an agent, used by the plan and the board. */
export function Picker({ state, pick, onClose, onChoose }: {
  state: State; pick: { title: string; agent: string; started: boolean } | null; onClose: () => void; onChoose: (agent: string) => void;
}) {
  const panel = useRef<HTMLDivElement>(null);
  const id = useId();
  useFocusTrap(!!pick, panel, { onEscape: onClose });
  useScrollLock(!!pick);
  const agents = state.agents.filter((a) => a.on);
  return (
    <AnimatePresence>
      {pick ? (
        <motion.div key="veil" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0, transition: { duration: 0.15 } }}
          className="fixed inset-0 z-50 grid place-items-center overflow-y-auto overscroll-contain bg-black/55 p-4"
          onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
          <motion.div ref={panel} role="dialog" aria-modal="true" aria-labelledby={id} tabIndex={-1} initial={{ scale: 0.96 }} animate={{ scale: 1 }}
            className="w-full max-w-[520px] rounded-[10px] bg-bg p-6 outline-none">
            <div className="flex items-start justify-between gap-3">
              <h2 id={id}>{pick.started ? "Who should take over?" : "Who should do this?"}</h2>
              <Close onClick={onClose} />
            </div>
            <p className="mt-1.5 mb-4 text-soft [overflow-wrap:anywhere]">
              {pick.started ? `The new agent continues “${pick.title}” from where it is. No work is lost.` : pick.title}
            </p>
            <div className="flex flex-col gap-2">
              {agents.map((a) => {
                const current = a.id === pick.agent;
                const free = usable(state, a);
                const skills = state.skills.filter((s) => a.skills.includes(s.id)).map((s) => s.name);
                return (
                  <button key={a.id} type="button" disabled={!free} aria-pressed={current} onClick={() => (current ? onClose() : onChoose(a.id))}
                    className={`flex items-center gap-3.5 rounded-[10px] border px-3.5 py-3 text-left transition-colors hover:border-ink disabled:opacity-55 ${current ? "border-ink ring-1 ring-ink" : "border-edge"}`}>
                    <Badge agent={a} pose={free ? (state.busy[a.id] ? "work" : "wait") : "sleep"} />
                    <span className="min-w-0 flex-1">
                      <span className="block font-medium [overflow-wrap:anywhere]">{a.name}</span>
                      <span className="flex items-center gap-2 text-sm text-soft"><Dot client={a.client} />
                        {free ? `${PLAN[a.client]}, ${modelName(state, a)}${state.busy[a.id] ? ", busy with another task" : ""}` : outText(state, a.client)}
                      </span>
                      <span className="line-clamp-2 block text-sm text-mute">{skills.length ? `Skills: ${skills.join(", ")}` : a.job}</span>
                    </span>
                    {current ? <span className="shrink-0 text-sm font-medium">Current</span> : null}
                  </button>
                );
              })}
            </div>
          </motion.div>
        </motion.div>
      ) : null}
    </AnimatePresence>
  );
}

export function Close({ onClick }: { onClick: () => void }) {
  return (
    <button type="button" aria-label="Close" onClick={onClick} className="-mt-2 -mr-2 grid size-11 shrink-0 place-items-center rounded-lg hover:bg-deep">
      <Icon name="close" />
    </button>
  );
}

export function options(state: State, client: Client, current: string) {
  const known = state.models[client];
  return current && !known.some((m) => m.id === current) ? [...known, { id: current, name: current }] : known;
}

/** One list with the models of both plans. */
export function ModelSelect({ state, id, value, className, disabled, onChange }: {
  state: State; id: string; value: { client: Client; model: string }; className?: string; disabled?: boolean; onChange: (client: Client, model: string) => void;
}) {
  return (
    <select id={id} className={className} disabled={disabled} value={`${value.client}|${value.model}`}
      onChange={(e) => { const [client, model] = e.target.value.split("|"); onChange(client as Client, model); }}>
      {(["claude", "codex"] as Client[]).map((c) => (
        <optgroup key={c} label={PLAN[c]}>
          <option value={`${c}|`}>{PLAN[c]}, default model</option>
          {options(state, c, value.client === c ? value.model : "").map((m) => <option key={m.id} value={`${c}|${m.id}`}>{m.name}</option>)}
        </optgroup>
      ))}
    </select>
  );
}

/** Which plan and model splits this project's goals into tasks. */
export function ManagerSelect({ state, id, className, disabled }: { state: State; id: string; className?: string; disabled?: boolean }) {
  const { run, error } = useAction();
  const { manager } = state;
  return (
    <>
      <ModelSelect state={state} id={id} className={className} disabled={disabled} value={manager}
        onChange={(client, model) => run("settings", { manager: { client, model, notion: manager.notion !== false } })} />
      <Trouble error={error} />
    </>
  );
}
