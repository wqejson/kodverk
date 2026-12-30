import { type ReactNode, useEffect, useRef, useState } from "react";
import { type Attached, attach } from "./api";
import { Icon } from "./parts";

const MOST = 10;
const read = (key: string): Attached[] => { try { return JSON.parse(sessionStorage.getItem(key) ?? "[]"); } catch { return []; } };
const size = (bytes: number) => bytes < 1000 ? `${bytes} B` : bytes < 1e6 ? `${Math.round(bytes / 1000)} KB` : `${(bytes / 1e6).toFixed(1)} MB`;
const address = (f: Attached) => `/api/file?id=${f.id}`;

/** Files for a message that is not sent yet. They are copied at once and survive a reload. */
export function useFiles(key: string) {
  const [files, setFiles] = useState(() => read(key));
  const [coming, setComing] = useState(0);
  const [error, setError] = useState("");
  const now = useRef(files);
  const keep = (next: Attached[]) => {
    now.current = next;
    setFiles(next);
    try { next.length ? sessionStorage.setItem(key, JSON.stringify(next)) : sessionStorage.removeItem(key); } catch { /* Private windows can refuse storage. */ }
  };
  const add = async (given: Iterable<File>) => {
    setError("");
    for (const file of [...given]) {
      if (now.current.length >= MOST) { setError(`You can attach up to ${MOST} files to one message.`); return; }
      setComing((n) => n + 1);
      try { keep([...now.current, await attach(file)]); }
      catch (problem) { setError(`${file.name}: ${(problem as Error).message}`); }
      finally { setComing((n) => n - 1); }
    }
  };
  return { files, coming, error, add, ids: files.map((f) => f.id), remove: (id: string) => keep(now.current.filter((f) => f.id !== id)), clear: () => { setError(""); keep([]); } };
}
type Files = ReturnType<typeof useFiles>;

/** Dropping anywhere in the window attaches, so a near miss never makes the browser leave the page. */
export function useDrop(add: Files["add"]) {
  const [over, setOver] = useState(false);
  const latest = useRef(add);
  latest.current = add;
  useEffect(() => {
    const has = (e: DragEvent) => !!e.dataTransfer?.types.includes("Files");
    const move = (e: DragEvent) => { if (has(e)) { e.preventDefault(); setOver(true); } };
    const leave = (e: DragEvent) => { if (!e.relatedTarget) setOver(false); };
    const drop = (e: DragEvent) => {
      if (!has(e)) return;
      e.preventDefault();
      setOver(false);
      latest.current(e.dataTransfer!.files);
    };
    window.addEventListener("dragover", move);
    window.addEventListener("dragleave", leave);
    window.addEventListener("drop", drop);
    return () => {
      window.removeEventListener("dragover", move);
      window.removeEventListener("dragleave", leave);
      window.removeEventListener("drop", drop);
    };
  }, []);
  return over;
}

/** Pasting a screenshot attaches it. Pasted text still goes into the box, even when the clipboard also has a picture of it. */
export const paste = (add: Files["add"]) => (e: React.ClipboardEvent) => {
  if (!e.clipboardData.files.length || e.clipboardData.types.includes("text/plain")) return;
  e.preventDefault();
  add(e.clipboardData.files);
};

export function AttachButton({ add }: { add: Files["add"] }) {
  const input = useRef<HTMLInputElement>(null);
  return (
    <>
      <input ref={input} type="file" multiple hidden onChange={(e) => { add(e.target.files ?? []); e.target.value = ""; }} />
      <button type="button" aria-label="Attach files" title="Attach files" onClick={() => input.current?.click()} className="grid size-11 shrink-0 place-items-center rounded-lg hover:bg-deep"><Icon name="attach" /></button>
    </>
  );
}

export function Unsent({ of }: { of: Files }) {
  return (
    <>
      {of.files.length || of.coming ? (
        <ul aria-label="Attached files" className="flex flex-wrap gap-2">
          {of.files.map((f) => (
            <Chip key={f.id} file={f}>
              <button type="button" aria-label={`Remove ${f.name}`} onClick={() => of.remove(f.id)} className="grid size-11 shrink-0 place-items-center rounded-lg hover:bg-deep"><Icon name="close" /></button>
            </Chip>
          ))}
          {of.coming ? <li role="status" className="flex min-h-[52px] items-center px-2 text-sm"><span className="shine">Attaching…</span></li> : null}
        </ul>
      ) : null}
      {of.error ? <p role="alert" className="text-sm text-del [overflow-wrap:anywhere]">{of.error}</p> : null}
    </>
  );
}

function Chip({ file: f, link, children }: { file: Attached; link?: boolean; children?: ReactNode }) {
  return (
    <li className={`flex min-h-[52px] max-w-full items-center gap-2.5 rounded-[10px] border border-line bg-bg p-1 ${children ? "" : "pr-3.5"}`}>
      {f.image ? <img src={address(f)} alt="" className="size-11 shrink-0 rounded-[10px] object-cover" /> : <span className="grid size-11 shrink-0 place-items-center rounded-[10px] bg-sunk"><Icon name="read" /></span>}
      <span className="min-w-0 text-sm">{link ? <a href={address(f)} download={f.name} className="block max-w-[220px] truncate font-medium underline underline-offset-2">{f.name}</a> : <span className="block max-w-[220px] truncate font-medium">{f.name}</span>}<span className="text-mute">{size(f.size)}</span></span>
      {children}
    </li>
  );
}

/** Pictures an agent took of its result, large enough to judge. Each opens in full. */
export function Pictures({ files, by }: { files: Attached[]; by: string }) {
  return (
    <section aria-label={`Pictures from ${by}`} className="flex flex-col gap-2.5">
      <h3 className="font-semibold">{files.length === 1 ? "Picture" : "Pictures"} from {by}</h3>
      <ul className="grid grid-cols-2 gap-3 max-sm:grid-cols-1">
        {files.map((f) => (
          <li key={f.id} className="min-w-0">
            <a href={address(f)} target="_blank" rel="noreferrer" className="block text-sm"><img src={address(f)} alt="" className="aspect-[16/10] w-full rounded-[10px] bg-sunk object-contain" /><span className="mt-1.5 block underline underline-offset-2 [overflow-wrap:anywhere]">{f.name}</span></a>
          </li>
        ))}
      </ul>
    </section>
  );
}

/** Files on a message that was sent. Pictures open, other files download. */
export function Sent({ files }: { files: Attached[] }) {
  return (
    <ul aria-label="Attached files" className="flex flex-wrap items-end gap-2">
      {files.map((f) => f.image ? (
        <li key={f.id}><a href={address(f)} target="_blank" rel="noreferrer" aria-label={`Open ${f.name}`} className="block overflow-hidden rounded-[10px] border border-line"><img src={address(f)} alt={f.name} className="h-28 max-w-[220px] object-cover" /></a></li>
      ) : (
        <Chip key={f.id} file={f} link />
      ))}
    </ul>
  );
}
