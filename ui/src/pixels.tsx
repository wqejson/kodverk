import { createContext, useContext, useEffect, useRef, useState, useSyncExternalStore } from "react";
import type { Agent, Client, State, Task } from "./api";
import sheet from "./pixels.json";
import image from "./pixels.png";

export type Pose = Exclude<keyof typeof sheet.poses, "baton">;
/** Whole numbers only, so every pixel stays square. */
export type Zoom = 1 | 2 | 3 | 4 | 5 | 6;
type Look = "plain" | "glasses" | "hat" | "beret" | "phones" | "cap";

/* The on/off switch is remembered in this browser, like the light and dark switch. */
const KEY = "kodverk-characters";
const watchers = new Set<() => void>();
let on = (localStorage.getItem(KEY) ?? localStorage.getItem("agentrelay-characters")) !== "0";
const watch = (tell: () => void) => { watchers.add(tell); return () => { watchers.delete(tell); }; };
export const useCharacters = () => useSyncExternalStore(watch, () => on);
export function showCharacters(value: boolean) {
  on = value;
  localStorage.setItem(KEY, value ? "1" : "0");
  watchers.forEach((tell) => tell());
}

const calm = matchMedia("(prefers-reduced-motion: reduce)");
const useCalm = () => useSyncExternalStore((tell) => { calm.addEventListener("change", tell); return () => calm.removeEventListener("change", tell); }, () => calm.matches);

/* What an agent wears follows from its name and job. Agents on the same plan differ as long as there are looks left. */
const WEARS: [Look, RegExp][] = [
  ["hat", /infra|devops|docker|terraform|kubernetes|deploy|server/i],
  ["beret", /design|style|css|visual|layout/i],
  ["glasses", /doc|write|readme|review|check|polish/i],
  ["phones", /develop|script|code|test|build/i],
];
const SPARE: Look[] = ["plain", "phones", "glasses", "beret", "hat"];
function dress(agents: Agent[]) {
  const looks: Record<string, Look> = {};
  for (const client of ["codex", "claude"]) {
    const taken = new Set<Look>();
    for (const a of agents.filter((a) => a.client === client)) {
      const fits = [a.name, a.job].flatMap((text) => WEARS.filter(([, words]) => words.test(text)).map(([look]) => look));
      looks[a.id] = [...fits, ...SPARE].find((look) => !taken.has(look)) ?? fits[0] ?? "plain";
      taken.add(looks[a.id]);
    }
  }
  return looks;
}

const Looks = createContext<Record<string, Look>>({});
const Planner = createContext<Client>("claude");
export function Cast({ agents, manager, children }: { agents: Agent[]; manager: Client; children: React.ReactNode }) {
  return <Planner value={manager}><Looks value={dress(agents)}>{children}</Looks></Planner>;
}

function Sprite({ client, look, pose, once, zoom, delay = 0, className = "" }: { client: Client; look: Look; pose: Pose; once?: Pose; zoom: number; delay?: number; className?: string }) {
  const el = useRef<HTMLSpanElement>(null);
  const played = useRef<Pose | undefined>(undefined);
  const still = useCalm();
  const row = sheet.looks.indexOf(`${client}-${look}`);
  const size = sheet.size * zoom;
  useEffect(() => {
    let timer = 0;
    const show = (column: number) => { if (el.current) el.current.style.backgroundPosition = `${-column * size}px ${-row * size}px`; };
    const loop = sheet.poses[pose];
    const play = (frames: number[][], i: number) => {
      show(frames[i][0]);
      if (still || (frames === loop && loop.length === 1)) return;
      const ended = i + 1 === frames.length;
      timer = window.setTimeout(() => {
        if (ended && frames !== loop) played.current = once;
        play(ended ? loop : frames, ended ? 0 : i + 1);
      }, frames[i][1]);
    };
    if (!once) played.current = undefined;
    if (once && once !== played.current && !still) {
      show(loop[0][0]);
      timer = window.setTimeout(() => play(sheet.poses[once], 0), delay);
    } else play(loop, 0);
    return () => clearTimeout(timer);
  }, [pose, once, delay, row, size, still]);
  return (
    <span ref={el} aria-hidden="true" className={`block shrink-0 bg-no-repeat [image-rendering:pixelated] ${className}`}
      style={{ width: size, height: size, backgroundImage: `url(${image})`, backgroundSize: `${sheet.columns * size}px auto` }} />
  );
}

/** An agent's character. The words beside it always say the same, so it is hidden from screen readers. */
export function Character({ agent, client, ...rest }: { agent?: Agent; client?: Client; pose: Pose; once?: Pose; zoom?: Zoom; delay?: number; className?: string }) {
  const looks = useContext(Looks);
  return useCharacters() ? <Sprite zoom={2} client={agent?.client ?? client ?? "claude"} look={agent ? looks[agent.id] ?? "plain" : "plain"} {...rest} /> : null;
}

/** The manager wears a cap, whichever plan it runs on. */
export function Manager(props: { pose: Pose; once?: Pose; zoom?: Zoom; className?: string }) {
  const client = useContext(Planner);
  return useCharacters() ? <Sprite zoom={2} client={client} look="cap" {...props} /> : null;
}

const ASKS = ["review", "failed", "outside"];

/** What an agent is doing overall, for its lane on the Board. */
export function agentPose(state: State, a: Agent): Pose {
  if (asking(state, a)) return "needs";
  if (state.busy[a.id]) return "work";
  if (state.blocked[a.client] || state.signed_out.includes(a.client)) return "sleep";
  return needsYou(state, a) ? "needs" : "wait";
}
export const asking = (state: State, a: Agent) => state.tasks.some((t) => t.asks?.some((x) => x.agent === a.id));
export const needsYou = (state: State, a: Agent) => state.tasks.some((t) => t.agent === a.id && ASKS.includes(t.state));

/** What an agent is doing about one task, where the page lists tasks. */
export function taskPose(state: State, t?: Task): Pose {
  if (t?.asks?.length) return "needs";
  if (t?.state === "working") return "work";
  if (t?.state === "review") return "show";
  if (t && ["failed", "outside"].includes(t.state)) return "needs";
  const client = state.agents.find((a) => a.id === t?.agent)?.client;
  return t && t.state !== "merged" && client && state.blocked[client] ? "sleep" : "wait";
}

/** How far a plan's 5-hour limit is used shows in how fresh its runner looks. */
export function limitPose(used: number, out: boolean): Pose {
  return out || used >= 100 ? "sleep" : used >= 75 ? "tired" : used >= 50 ? "walk" : "jog";
}

/** True from the moment a value becomes true while the person is watching, not when they arrive later. */
export function useBecame(value: boolean) {
  const [seen, setSeen] = useState({ value, became: false });
  if (seen.value !== value) setSeen({ value, became: value });
  return seen.value === value ? seen.became : value;
}

/** True for a moment after a task that already has work moves to another agent. */
export function useMoved(agent: string, begun: boolean) {
  const before = useRef(agent);
  const [moved, setMoved] = useState(false);
  useEffect(() => {
    if (before.current === agent) return;
    before.current = agent;
    if (!begun) return;
    setMoved(true);
    const timer = window.setTimeout(() => setMoved(false), 3400);
    return () => clearTimeout(timer);
  }, [agent, begun]);
  return moved;
}
