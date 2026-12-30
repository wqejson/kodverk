import { useCallback, useEffect, useRef, useState } from "react";

export type Client = "claude" | "codex";
export type TaskState = "waiting" | "queued" | "working" | "review" | "merged" | "stopped" | "closed" | "limit" | "failed" | "outside";

export interface Agent { id: string; name: string; client: Client; model: string; effort?: string; job: string; skills: string[]; perms: string[]; backup: string; on: boolean }
export interface Event { at: string; agent: string; kind: string; text: string; ok?: boolean; blocked?: boolean; how?: string; by?: string; output?: string; task?: string; title?: string }
export interface Result { command: string; ok: boolean; missing?: string; code: number | null; tail: string; seconds: number }
export interface Span { agent: string; name: string; client: Client; start: number; end: number }
/** What runs used. The cached part was read again without being worked through again. */
export interface Tokens { new: number; cached: number }
/** What a model of the other plan said about a finished task. When it was skipped, any problems are from the round before. */
export interface Verdict { client: Client; state: "ok" | "problems" | "skipped"; summary: string; problems: Problem[]; fixed: number }
/** Only a "must" sends work back. Reviews from before weights have none, and count as "must". */
export interface Problem { weight?: "must" | "minor"; file: string; problem: string; fix: string; again?: boolean }
/** Something an agent may only do with the person's yes. */
export interface Ask { id: string; agent: string; what: "command" | "file" | "network" | "notion" | "other"; text: string; why: string; browser: boolean; grave?: boolean }
export interface Task {
  id: string; title: string; goal: string; agent: string; state: TaskState; files: string[]; after: string[]; waits: string[]; holder: string | null;
  stop: { why: string; text: string; files?: string[] } | null; checking: boolean; checks: string[]; results: Result[]; summary: string; remaining: string;
  asked: string; spans: Span[]; base: string; merged: string | null; nothing: boolean; steps: number; recent: Event[]; first: number; asks?: Ask[];
  tokens?: { work: Tokens; review: Tokens }; retry?: number | null; reviewing?: Client | null; review?: Verdict | null; pictures?: Attached[]; stuck?: "" | "unchanged" | "again"; // Missing until a server from before reviews restarts.
}
export interface Draft { task?: string; key: string; title: string; goal: string; agent: string; wants?: Client | ""; why: string; files: string[]; attachments?: string[]; after: string[]; checks: string[] }
/** An agent the manager suggests. It exists only once the person starts the plan. */
export interface Hire { key: string; name: string; client: Client; model: string; job: string; why: string; instead: string }
/** One message from the person, and what the manager made of it. */
export interface Turn {
  id: string; text: string; at: string; reply: string; drafts: Draft[]; error: string; files?: Attached[]; steps?: number; recent?: Event[]; tokens?: Tokens; // The last three are missing until a server from before an update restarts.
  retry?: boolean; hires?: Hire[]; planner?: Client; instead?: Client | ""; // Who planned it, and the manager that was out of limit.
  state: "planning" | "planned" | "started" | "failed" | "answered" | "replaced" | "dropped";
}
export interface Attached { id: string; name: string; size: number; image: boolean }
export interface Skill { id: string; name: string; when: string; body?: string; mark?: string; source: string; path: string }
/** One line of the project's memory, which the manager reads for every goal. */
export interface Note { id: string; text: string }
/** A note that the manager or an agent suggests. */
export interface Idea extends Note { task?: string; goal?: string; turn?: string }
export interface Limit { used: number; resets: number | null; seen: number; by: Record<string, number>; days: Record<string, number> }
export interface Model { id: string; name: string }
export interface State {
  project: string; folder: string; branch: string; now: number;
  goal: { id: string; title: string; turns: Turn[] };
  goals: { id: string; title: string; at: string; state: string }[];
  tasks: Task[]; agents: Agent[]; busy: Record<string, string>; manager: { client: Client; model: string; notion?: boolean }; models: Record<Client, Model[]>;
  reviewer?: { on: boolean } & Record<Client, string>;
  limits: Partial<Record<Client, { five_hour?: Limit; weekly?: Limit }>>; blocked: Record<Client, { until: number | null } | null>;
  alerts: { levels: number[]; shown: number[]; app: boolean; mac: boolean; weekly: boolean; recent: { id: number; text: string; at: string }[]; unread: number };
  memory?: { notes: Note[]; ideas: Idea[]; page: number }; // Missing until a server from before this update restarts.
  free?: boolean; // Every request is allowed until Kodverk closes. Missing until an older server restarts.
  banner: string; skills: Skill[]; signed_out: Client[]; setup: Setup;
}
export interface Account { state: "checking" | "missing" | "out" | "waiting" | "in"; text: string }
/** A client's own connection to Notion. "unknown" means Notion could not be reached. */
export interface Link { state: "checking" | "off" | "waiting" | "on" | "unknown"; text: string }
export interface Setup {
  notion?: Record<Client, Link>; // Missing until a server from before this update restarts.
  accounts: Record<Client, Account>; home: string; window: boolean; recent: { path: string; name: string }[];
  folder: { path: string; name: string; trusted: boolean; open: boolean; settings: string[]; first: boolean; identity: boolean } | null;
}
/** What the server sends before a project is open. */
export type Closed = { project: null; now: number; setup: Setup };

/** Seconds without any step after which a working agent may be stuck. */
const QUIET = 600;
export function quiet(state: State, t: Task) {
  const last = t.recent[t.recent.length - 1];
  if (t.state !== "working" || t.checking || t.reviewing || t.retry || t.asks?.length || !last) return 0;
  const seconds = state.now - Date.parse(last.at) / 1000;
  return seconds > QUIET ? Math.floor(seconds / 60) : 0;
}

export const PLAN: Record<Client, string> = { codex: "Codex", claude: "Claude" };
export const clientColor = (client?: Client) => `var(--${client ?? "mute"})`;

export class Problem extends Error {
  conflict?: string[];
}

async function read(response: Response) {
  const data = await response.json().catch(() => ({ error: "Kodverk gave an answer this page cannot read. Reload it." }));
  if (!response.ok) {
    const problem = new Problem(data.error || "That did not work. Try again.");
    problem.conflict = data.conflict;
    throw problem;
  }
  return data;
}

const offline = () => {
  throw new Problem("Kodverk is not running. Start it again with “kodverk ui”.");
};
export const get = (path: string) => fetch(`/api/${path}`).catch(offline).then(read);
export const post = (action: string, body: object = {}) =>
  fetch(`/api/${action}`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }).catch(offline).then(read);

export const attach = (file: File): Promise<Attached> =>
  fetch(`/api/attach?name=${encodeURIComponent(file.name)}`, { method: "POST", headers: { "Content-Type": "application/octet-stream" }, body: file }).catch(() => {
    throw new Problem("It could not be read. It may be a folder, or too large.");
  }).then(read);

/** The engine's state, pushed after every change. */
export function useLive() {
  const [state, setState] = useState<State | Closed | null>(null);
  const [lost, setLost] = useState(false);
  useEffect(() => {
    let source: EventSource, retry: number, closed = false;
    const connect = () => {
      source = new EventSource("/api/live");
      source.onmessage = (message) => {
        setState(JSON.parse(message.data));
        setLost(false);
      };
      source.onerror = () => {
        source.close();
        setLost(true);
        if (!closed) retry = window.setTimeout(connect, 2000);
      };
    };
    connect();
    return () => {
      closed = true;
      clearTimeout(retry);
      source.close();
    };
  }, []);
  return { state, lost };
}

/** Which log to open: everything an agent did, one task, or how a message was planned. */
export type LogOf = { agent: string } | { task: string; title: string } | { plan: string };

/** Runs an action, blocks a second press, and keeps its error next to the button. */
export function useAction() {
  const [busy, setBusy] = useState("");
  const [error, setError] = useState<Problem | null>(null);
  const run = useCallback(async (action: string, body: object = {}) => {
    setBusy(action);
    setError(null);
    try {
      return await post(action, body);
    } catch (problem) {
      setError(problem as Problem);
      return null;
    } finally {
      setBusy("");
    }
  }, []);
  return { run, busy, error, clear: () => setError(null) };
}

/** The open screen and selected item live in the address, so reload and Back work. */
export function useRoute() {
  const parse = () => {
    const [screen, id] = window.location.hash.replace(/^#\/?/, "").split("/");
    return { screen: screen || "goal", id: id ? decodeURIComponent(id) : "" };
  };
  const [route, setRoute] = useState(parse);
  useEffect(() => {
    const change = () => setRoute(parse());
    window.addEventListener("hashchange", change);
    return () => window.removeEventListener("hashchange", change);
  }, []);
  return route;
}
export const go = (screen: string, id = "") => {
  window.location.hash = `/${screen}${id ? `/${encodeURIComponent(id)}` : ""}`;
};

/** A text field that saves shortly after typing stops, and when it loses focus. */
export function useText(value: string, save: (text: string) => Promise<unknown> | void) {
  const [text, setText] = useState(value);
  const timer = useRef<number | undefined>(undefined);
  const latest = useRef({ text, value, save, dirty: false });
  latest.current.value = value;
  latest.current.save = save;
  const flush = useCallback(() => {
    clearTimeout(timer.current);
    if (latest.current.dirty) {
      latest.current.dirty = false;
      if (latest.current.text !== latest.current.value) latest.current.save(latest.current.text);
    }
  }, []);
  useEffect(() => {
    if (!latest.current.dirty) setText(value);
  }, [value]);
  useEffect(() => flush, [flush]);
  return {
    value: text,
    onChange: (event: { target: { value: string } }) => {
      setText(event.target.value);
      latest.current.text = event.target.value;
      latest.current.dirty = true;
      clearTimeout(timer.current);
      timer.current = window.setTimeout(flush, 900);
    },
    onBlur: flush,
  };
}

const time = new Intl.DateTimeFormat(undefined, { hour: "2-digit", minute: "2-digit" });
const second = new Intl.DateTimeFormat(undefined, { hour: "2-digit", minute: "2-digit", second: "2-digit", hourCycle: "h23" });
const day = new Intl.DateTimeFormat(undefined, { weekday: "long", hour: "2-digit", minute: "2-digit" });
const dated = new Intl.DateTimeFormat(undefined, { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
export const clock = (at: string, short = false) => {
  const date = new Date(at);
  return (date.toDateString() === new Date().toDateString() ? (short ? time : second) : dated).format(date);
};
export const moment = (at: string | number) => {
  const date = new Date(typeof at === "number" ? at * 1000 : at);
  return date.toDateString() === new Date().toDateString() ? time.format(date) : day.format(date);
};
export const count = (n: number, word: string) => `${n} ${word}${n === 1 ? "" : "s"}`;
const short = new Intl.NumberFormat("en", { notation: "compact", maximumSignificantDigits: 3 });
export const tokens = (used?: Tokens) => (used && (used.new || used.cached) ? `${short.format(used.new)} tokens${used.cached ? `, plus ${short.format(used.cached)} from the cache` : ""}` : "");
export const list = (names: string[]) => new Intl.ListFormat("en", { type: "conjunction" }).format(names);

export function modelName(state: State, agent: { client: Client; model: string }) {
  if (!agent.model) return "default model";
  return state.models[agent.client].find((m) => m.id === agent.model)?.name ?? agent.model;
}
export function outText(state: State, client: Client) {
  if (state.signed_out.includes(client)) return `${PLAN[client]} is not signed in`;
  const until = state.blocked[client]?.until;
  return `${PLAN[client]} is out of limit${until ? ` until ${moment(until)}` : ""}`;
}
export const usable = (state: State, agent?: Agent) => !!agent && agent.on && !state.signed_out.includes(agent.client) && !state.blocked[agent.client];
