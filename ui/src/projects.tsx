import { useEffect, useRef, useState } from "react";
import { type State, go, useAction } from "./api";
import { Icon, Trouble } from "./parts";
import { shorten } from "./setup";

/** The project's name in the header. Opens a short list of places to go. */
export function Projects({ state, logo }: { state: State; logo: React.ReactNode }) {
  const [open, setOpen] = useState(false);
  const { run, busy, error, clear } = useAction();
  const box = useRef<HTMLDivElement>(null);
  const button = useRef<HTMLButtonElement>(null);
  const { recent } = state.setup;
  useEffect(() => {
    if (!open) return;
    const away = (e: Event) => { if (!box.current?.contains(e.target as Node)) setOpen(false); };
    const key = (e: KeyboardEvent) => { if (e.key === "Escape") { setOpen(false); button.current?.focus(); } };
    document.addEventListener("pointerdown", away);
    document.addEventListener("focusin", away);
    document.addEventListener("keydown", key);
    return () => { document.removeEventListener("pointerdown", away); document.removeEventListener("focusin", away); document.removeEventListener("keydown", key); };
  }, [open]);
  const leave = (id: string) => { setOpen(false); go("setup", id); };
  const change = async (path: string) => { if (await run("folder", { path })) { setOpen(false); go("goal"); } };
  const row = "flex min-h-11 w-full items-center gap-3 rounded-[10px] px-3 py-2 text-left hover:bg-sunk disabled:opacity-55";
  return (
    <div ref={box} className="relative -mx-2 min-w-0">
      <button ref={button} type="button" aria-expanded={open} aria-label={`Switch project, now ${state.project}`} onClick={() => { clear(); setOpen(!open); }}
        className="flex max-w-full items-center gap-2.5 rounded-lg px-2 py-1 text-left hover:bg-sunk">
        {logo}
        <span className="min-w-0 leading-tight"><strong className="block font-semibold">Kodverk</strong>
          <span className="flex items-center gap-1 text-sm text-mute"><span className="truncate">{state.project}{state.branch ? `, ${state.branch}` : ""}</span><Icon name="down" className="size-3" /></span></span>
      </button>
      {open ? (
        <div className="enter absolute top-full left-0 z-40 mt-2 max-h-[calc(100vh-90px)] w-[min(340px,calc(100vw-32px))] overflow-y-auto overscroll-contain rounded-[10px] border border-edge bg-bg p-2 shadow-lg">
          <div className="flex items-center gap-3 px-3 py-2">
            <span className="min-w-0 flex-1"><span className="block font-medium [overflow-wrap:anywhere]">{state.project}</span><span className="block text-sm text-soft [overflow-wrap:anywhere]">{shorten(state.setup, state.folder)}</span></span>
            <Icon name="result" className="text-ok" /><span className="sr-only">Open now</span>
          </div>
          {recent.slice(0, 5).map((r) => (
            <button key={r.path} type="button" disabled={!!busy} onClick={() => change(r.path)} className={row}>
              <span className="min-w-0"><span className="block font-medium [overflow-wrap:anywhere]">{r.name}</span><span className="block text-sm text-soft [overflow-wrap:anywhere]">{shorten(state.setup, r.path)}</span></span>
            </button>
          ))}
          <div className="p-1 empty:hidden"><Trouble error={error} /></div>
          <div className="mt-1 border-t border-line pt-1">
            <button type="button" onClick={() => leave("folder")} className={`${row} font-medium`}>Open another folder…</button>
            <button type="button" onClick={() => leave("")} className={`${row} font-medium`}>Accounts and sign out</button>
          </div>
        </div>
      ) : null}
    </div>
  );
}
