import { motion } from "motion/react";
import { StrictMode, useEffect, useLayoutEffect, useRef, useState } from "react";
import { createRoot } from "react-dom/client";
import { Button } from "@/components/button";
import { Agents } from "./agents";
import { type LogOf, type Client, PLAN, type Closed, type State, clientColor, go, moment, post, useLive, useRoute } from "./api";
import { Asks } from "./asks";
import { Board } from "./board";
import { Goal } from "./goal";
import { FullLog } from "./log";
import { Memory } from "./memory";
import { Notice } from "./parts";
import { Cast } from "./pixels";
import { Review } from "./review";
import { Projects } from "./projects";
import { Setup } from "./setup";
import { Skills } from "./skills";
import "./styles.css";
import { Usage } from "./usage";

function Meter({ state, client }: { state: State; client: Client }) {
  const limit = state.limits[client]?.five_hour;
  const known = limit && !state.signed_out.includes(client) && !(limit.resets && limit.resets * 1000 < Date.now());
  return (
    <span className="grid grid-cols-[auto_auto] justify-between gap-x-3 gap-y-0.5">
      <span>{PLAN[client]}</span>
      <span className="font-semibold">{known ? `${Math.round(limit.used)}%` : "–"}{known ? null : <span className="sr-only">not known yet</span>}</span>
      <span aria-hidden="true" className="col-span-2 h-1 w-[104px] overflow-hidden rounded-sm bg-deep max-sm:w-20"><span className="run block h-full" style={{ width: `${known ? Math.min(limit.used, 100) : 0}%`, background: clientColor(client) }} /></span>
    </span>
  );
}

function useDark() {
  const [dark, setDark] = useState(() => {
    const saved = localStorage.getItem("kodverk-dark") ?? localStorage.getItem("agentrelay-dark");
    return saved ? saved === "1" : matchMedia("(prefers-color-scheme: dark)").matches;
  });
  useLayoutEffect(() => { document.documentElement.classList.toggle("dark", dark); }, [dark]);
  return [dark, () => { localStorage.setItem("kodverk-dark", dark ? "0" : "1"); setDark(!dark); }] as const;
}

function Logo() {
  return <svg width="30" height="30" viewBox="0 0 30 30" shapeRendering="crispEdges" aria-hidden="true" className="shrink-0"><path d="M3 0h6v12h6v6h-6v12h-6z" fill="currentColor" /><path d="M21 0h6v6h-6zM15 6h6v6h-6z" fill="#5b86ff" /><path d="M15 18h6v6h-6zM21 24h6v6h-6z" fill="#f0752f" /></svg>;
}

const Lost = ({ now }: { now: number }) => <div role="alert" className="w bg-del-bg py-3 text-del">Kodverk is not answering. This is how things were at {moment(now)}. If you closed it, run “kodverk ui” again.</div>;

function App() {
  const { state, lost } = useLive();
  const [dark, flipDark] = useDark();
  if (!state) return <p className="p-10 text-center text-soft">{lost ? "Kodverk is not running, or this address has expired. Run “kodverk ui” again and use the page it opens." : "Opening Kodverk…"}</p>;
  if (state.project === null) return <Welcome state={state} lost={lost} />;
  if (!state.goals) return <p className="p-10 text-center text-soft">Kodverk was updated while it was open. When no agent is working, press Ctrl-C in its terminal window and run “kodverk ui” again.</p>;
  return <Project key={state.folder} state={state} lost={lost} dark={dark} flipDark={flipDark} />;
}

function Welcome({ state, lost }: { state: Closed; lost: boolean }) {
  // Stay on this screen when the project opens, so the last steps are not swept away.
  useEffect(() => { document.title = "Set up · Kodverk"; go("setup"); }, []);
  return (
    <main className="flex w-full flex-col">
      <span className="w flex items-center gap-2.5 pt-5"><Logo /><strong className="text-lg font-semibold">Kodverk</strong></span>
      {lost ? <Lost now={state.now} /> : null}
      <Setup info={state.setup} ready={false} />
    </main>
  );
}

function Project({ state, lost, dark, flipDark }: { state: State; lost: boolean; dark: boolean; flipDark: () => void }) {
  const { screen, id } = useRoute();
  const [log, setLog] = useState<LogOf | null>(null);
  const [seen, setSeen] = useState<number | null>(null);
  const nav = useRef<HTMLElement>(null);
  const head = useRef<HTMLElement>(null);

  useEffect(() => {
    // The header stays on screen. Where it needs more than one row, only the row of tabs does.
    const measure = () => {
      if (!head.current || !nav.current) return;
      const top = nav.current.offsetTop;
      const lift = top > 40 ? top - 6 : 0;
      document.documentElement.style.setProperty("--lift", `${-lift}px`);
      document.documentElement.style.setProperty("--head", `${head.current.offsetHeight - lift}px`);
    };
    const watch = new ResizeObserver(measure);
    for (const part of [head.current, nav.current]) if (part) watch.observe(part);
    return () => watch.disconnect();
  }, []);
  const newest = state.alerts.recent[0];
  useEffect(() => { if (seen === null) setSeen(newest?.id ?? 0); }, [state, seen, newest]);
  useEffect(() => { if (screen === "usage" && newest) setSeen(newest.id); }, [screen, newest]);
  useEffect(() => {
    window.scrollTo(0, 0);
    const tab = nav.current?.querySelector<HTMLElement>("[aria-current=page]");
    if (tab && nav.current) nav.current.scrollLeft = tab.offsetLeft - (nav.current.clientWidth - tab.offsetWidth) / 2;
    document.title = `${screen === "setup" ? "Folder and accounts" : `${screen[0].toUpperCase()}${screen.slice(1)}`} · ${state.project} · Kodverk`;
  }, [screen, state.project]);

  const signedIn = Object.values(state.setup.accounts).some((a) => a.state === "in" || a.state === "checking");
  const review = state.tasks.filter((t) => t.state === "review").length;
  const asks = state.tasks.reduce((n, t) => n + (t.asks?.length ?? 0), 0);
  const ideas = state.memory?.ideas.length ?? 0;
  const waiting = state.alerts.unread && screen !== "usage" ? state.alerts.unread : 0;
  // Yellow means that the person has to do something. The other counts are only news.
  const tabs: [string, string, number?, string?, boolean?][] = [["goal", "Goal"], ["board", "Board", asks, "questions for you", true], ["review", "Review", review, "waiting for you", true],
    ["agents", "Agents"], ["skills", "Skills"], ["memory", "Memory", ideas, "suggested"], ["usage", "Usage", waiting, "new alerts"]];
  const toast = state.alerts.app && newest && seen !== null && newest.id > seen && !(state.banner && screen === "board") ? newest : null;
  return (
    <Cast agents={state.agents} manager={state.manager.client}>
    <div className="flex min-h-screen flex-col leading-normal">
      <a href="#main" onClick={(e) => { e.preventDefault(); document.getElementById("main")?.focus(); }} className="absolute left-[-999px] z-50 rounded-lg bg-ink px-4 py-3 text-bg focus:top-4 focus:left-4">Skip to the page</a>
      <header ref={head} className="w sticky top-(--lift) z-20 flex flex-wrap items-center gap-x-8 gap-y-1 bg-bg pt-3 pb-1.5 has-[button:focus-visible]:top-0">
        <Projects state={state} logo={<Logo />} />
        <nav ref={nav} aria-label="Screens" className="relative flex max-w-full gap-x-6 overflow-x-auto [scrollbar-width:none] max-[1180px]:order-last max-[1180px]:basis-full">
          {tabs.map(([key, label, n, what, need]) => (
            <a key={key} href={`#/${key}`} aria-current={screen === key ? "page" : undefined}
              className={`relative flex min-h-11 shrink-0 items-center font-medium transition-colors focus-visible:-outline-offset-3 ${key === "agents" ? "ml-6 before:absolute before:-left-6 before:h-5 before:w-px before:bg-edge" : ""} ${screen === key ? "text-ink" : "text-mute hover:text-ink"}`}>
              {label}
              {n ? <span className={`ml-[7px] rounded-[9px] px-[7px] text-[13px] leading-5 font-semibold ${need ? "bg-alert text-night" : "bg-deep text-ink"}`}>{n}<span className="sr-only"> {what}</span></span> : null}
              {screen === key ? <motion.span layoutId="tab" className="absolute inset-x-0 bottom-0 h-[3px] bg-ink" transition={{ duration: 0.4, ease: [0.16, 1, 0.3, 1] }} /> : null}
            </a>
          ))}
        </nav>
        <div className="ml-auto flex items-center gap-1.5 max-[1180px]:ml-auto max-sm:ml-0">
          <button type="button" aria-label="See usage" onClick={() => go("usage")} className="flex min-h-11 items-center gap-6 rounded-lg px-2.5 text-sm font-medium hover:bg-sunk max-sm:pl-0"><Meter state={state} client="codex" /><Meter state={state} client="claude" /></button>
          <button type="button" aria-label={dark ? "Use light colours" : "Use dark colours"} onClick={flipDark} className="grid size-11 place-items-center rounded-lg hover:bg-sunk">
            <svg width="20" height="20" viewBox="0 0 20 20" aria-hidden="true"><circle cx="10" cy="10" r="7.2" fill="none" stroke="currentColor" strokeWidth="1.6" /><path d="M10 2.800a7.200 7.200 0 0 1 0 14.400z" fill="currentColor" /></svg>
          </button>
        </div>
      </header>
      <main id="main" tabIndex={-1} className="flex w-full flex-1 flex-col">
        {lost ? <Lost now={state.now} />
          : toast ? <Notice actions={<><Button variant="outline" onClick={() => { setSeen(toast.id); go("usage"); }}>See usage</Button><Button variant="outline" onClick={() => { setSeen(toast.id); post("settings", { read: true }); }}>Dismiss</Button></>}>{toast.text}</Notice> : null}
        <Asks state={state} />
        {screen === "setup" || !signedIn ? <Setup info={state.setup} ready={signedIn} choosing={id === "folder"} />
          : screen === "board" ? <Board state={state} focus={id} onLog={setLog} />
          : screen === "review" ? <Review state={state} id={id} onLog={setLog} />
          : screen === "agents" ? <Agents state={state} id={id} onLog={setLog} />
          : screen === "skills" ? <Skills state={state} id={id} />
          : screen === "memory" ? <Memory state={state} />
          : screen === "usage" ? <Usage state={state} />
          : <Goal state={state} onLog={setLog} />}
      </main>
      <FullLog state={state} of={log} onClose={() => setLog(null)} />
    </div>
    </Cast>
  );
}

createRoot(document.getElementById("root")!).render(<StrictMode><App /></StrictMode>);
