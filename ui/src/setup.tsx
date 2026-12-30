import { type ReactNode, useState } from "react";
import { Button } from "@/components/button";
import { type Account, type Client, type Link, PLAN, type Setup as Info, clientColor, go, list, useAction } from "./api";
import { Confirm, Field, Head, Icon, Quiet, Trouble } from "./parts";

const NEEDS: Record<Client, string> = { codex: "Uses your ChatGPT plan", claude: "Uses your Claude plan" };
const INSTALL: Record<Client, string> = { codex: "npm install -g @openai/codex", claude: "curl -fsSL https://claude.ai/install.sh | bash" };
const TERMINAL: Record<Client, string> = { codex: "codex login", claude: "claude auth login" };

function Section({ title, about, children }: { title: string; about: string; children: ReactNode }) {
  return (
    <section aria-label={title} className="flex flex-wrap gap-x-10 gap-y-4 border-t border-line py-6">
      <div className="basis-[300px] max-sm:basis-full">
        <h2>{title}</h2>
        <p className="mt-1.5 text-soft">{about}</p>
      </div>
      <div className="flex min-w-0 flex-1 basis-[340px] flex-col gap-4">{children}</div>
    </section>
  );
}

function AccountRow({ client, account }: { client: Client; account: Account }) {
  const { run, busy, error } = useAction();
  const [leaving, setLeaving] = useState(false);
  const { state, text } = account;
  const name = PLAN[client];
  return (
    <div className="flex flex-col gap-2.5">
      <div className="flex min-h-11 flex-wrap items-center justify-between gap-x-4 gap-y-2">
        <span className="flex items-center gap-3">
          <span aria-hidden="true" className="size-3 shrink-0 rounded-full" style={{ background: clientColor(client) }} />
          <span><span className="block leading-snug font-medium">{name}</span>
            <span className="block text-sm text-soft">{state === "in" ? <span className="flex items-center gap-1.5"><Icon name="result" className="text-ok" />Signed in</span> : state === "waiting" ? "Finish signing in, in the browser tab that opened" : state === "missing" ? "Not installed on this Mac" : state === "checking" ? "Checking…" : NEEDS[client]}</span></span>
        </span>
        {state === "in" ? <Confirm label="Sign out" sure={`Yes, sign out of ${name}`} keep="Stay signed in" disabled={!!busy} onConfirm={() => run("sign-out", { client })} onAsk={setLeaving} /> : null}
        {state === "out" ? <Button disabled={!!busy} onClick={() => run("sign-in", { client })}>Sign in to {name}</Button> : null}
        {state === "waiting" ? <Button variant="outline" disabled={!!busy} onClick={() => run("cancel-sign-in", { client })}>Cancel</Button> : null}
        {state === "missing" ? <Button variant="outline" disabled={!!busy} onClick={() => run("check-accounts")}>{busy ? "Checking…" : "Check again"}</Button> : null}
      </div>
      {leaving && state === "in" ? <p className="text-sm text-soft">This signs {name} out everywhere on this Mac, also in Terminal. Your projects and tasks stay.</p> : null}
      {state === "missing" ? <p className="text-soft">Run this in Terminal, then check again: <span className="chip code [overflow-wrap:anywhere] select-all">{INSTALL[client]}</span></p> : null}
      {state === "waiting" ? <p className="text-sm text-soft">No tab? Cancel, then run <span className="code select-all">{TERMINAL[client]}</span> in Terminal.</p> : null}
      {text && state === "out" ? <p role="alert" className="rounded-[10px] bg-del-bg px-4 py-2.5 text-del [overflow-wrap:anywhere]">{text}</p> : null}
      <Trouble error={error} />
    </div>
  );
}

function NotionRow({ client, link, signedIn }: { client: Client; link: Link; signedIn: boolean }) {
  const { run, busy, error } = useAction();
  const { state, text } = link;
  const name = PLAN[client];
  return (
    <div className="flex flex-col gap-2.5">
      <div className="flex min-h-11 flex-wrap items-center justify-between gap-x-4 gap-y-2">
        <span className="flex items-center gap-3">
          <span aria-hidden="true" className="size-3 shrink-0 rounded-full" style={{ background: clientColor(client) }} />
          <span><span className="block leading-snug font-medium">Notion for {name}</span>
            <span className="block text-sm text-soft">{state === "on" ? <span className="flex items-center gap-1.5"><Icon name="result" className="text-ok" />Connected</span> : state === "waiting" ? "Choose your workspace in the browser tab that opened" : state === "checking" ? "Checking…" : state === "unknown" ? "Could not reach Notion" : signedIn ? "Not connected" : `Sign in to ${name} first`}</span></span>
        </span>
        {state === "on" ? <Confirm label="Disconnect" sure={`Yes, disconnect ${name}`} keep="Stay connected" disabled={!!busy} onConfirm={() => run("disconnect-notion", { client })} /> : null}
        {state === "off" && signedIn ? <Button variant="outline" disabled={!!busy} onClick={() => run("connect-notion", { client })}>Connect Notion to {name}</Button> : null}
        {state === "waiting" ? <Button variant="outline" disabled={!!busy} onClick={() => run("cancel-notion", { client })}>Cancel</Button> : null}
        {state === "unknown" ? <Button variant="outline" disabled={!!busy} onClick={() => run("check-notion")}>{busy ? "Checking…" : "Check again"}</Button> : null}
      </div>
      {text && state === "off" ? <p role="alert" className="rounded-[10px] bg-del-bg px-4 py-2.5 text-del [overflow-wrap:anywhere]">{text}</p> : null}
      <Trouble error={error} />
    </div>
  );
}

export const shorten = (info: Info, p: string) => (p.startsWith(`${info.home}/`) ? `~${p.slice(info.home.length)}` : p);

function Folder({ info, choosing, onDone }: { info: Info; choosing: boolean; onDone: () => void }) {
  const { run, busy, error } = useAction();
  const [path, setPath] = useState("");
  const [typing, setTyping] = useState(!info.window);
  const [changing, setChanging] = useState(choosing);
  const { folder } = info;
  const short = (p: string) => shorten(info, p);
  const pick = async (action: string, body = {}) => { if (await run(action, body)) { setChanging(false); onDone(); } };
  if (folder && !changing) return (
    <div className="flex min-h-11 flex-wrap items-center justify-between gap-x-4 gap-y-2">
      <span className="min-w-0"><span className="block leading-snug font-medium [overflow-wrap:anywhere]">{folder.name}</span><span className="block text-sm text-soft [overflow-wrap:anywhere]">{short(folder.path)}</span></span>
      <Button variant="outline" onClick={() => setChanging(true)}>Change folder</Button>
    </div>
  );
  return (
    <>
      <div className="flex flex-wrap items-center gap-2.5">
        {info.window ? <Button disabled={!!busy} onClick={() => pick("choose-folder")}>{busy === "choose-folder" ? "Waiting for the folder window…" : "Choose a folder…"}</Button> : null}
        {!typing ? <Quiet onClick={() => setTyping(true)}>Type its path instead</Quiet> : null}
        {folder ? <Quiet onClick={() => { setChanging(false); onDone(); }}>Keep {folder.name}</Quiet> : null}
      </div>
      {typing ? (
        <form className="flex flex-wrap items-end gap-2.5" onSubmit={(e) => { e.preventDefault(); if (path.trim()) pick("folder", { path }); }}>
          <div className="min-w-0 flex-1 basis-60"><Field label="Path of the folder">{(id) => <input id={id} value={path} onChange={(e) => setPath(e.target.value)} spellCheck={false} autoComplete="off" placeholder="~/projects/my-app…" className="code w-full" />}</Field></div>
          <Button type="submit" variant={info.window ? "outline" : "primary"} disabled={!path.trim() || !!busy}>Use this folder</Button>
        </form>
      ) : null}
      <Trouble error={error} />
      {info.recent.length ? (
        <div>
          <h3 className="mb-1">Recent folders</h3>
          {info.recent.map((r) => (
            <div key={r.path} className="flex items-center gap-2 border-t border-line">
              <button type="button" disabled={!!busy} onClick={() => pick("folder", { path: r.path })} className="min-w-0 flex-1 rounded-[10px] py-2.5 text-left hover:underline">
                <span className="block font-medium [overflow-wrap:anywhere]">{r.name}</span><span className="block text-sm text-soft [overflow-wrap:anywhere]">{short(r.path)}</span>
              </button>
              <button type="button" aria-label={`Forget ${r.name} and stop trusting it`} title="Forget and stop trusting" onClick={() => run("forget-folder", { folder: r.path })} className="grid size-11 shrink-0 place-items-center rounded-lg hover:bg-deep"><Icon name="close" /></button>
            </div>
          ))}
        </div>
      ) : null}
    </>
  );
}

function Trust({ folder }: { folder: NonNullable<Info["folder"]> }) {
  const { run, busy, error } = useAction();
  if (folder.trusted) return <span className="flex min-h-11 items-center gap-2.5"><Icon name="result" className="size-5 text-ok" />You trust this folder</span>;
  return (
    <>
      <ul className="flex list-disc flex-col gap-1.5 pl-5">
        <li>Claude and Codex can read everything in {folder.name}, and change files in their own copies of it.</li>
        <li>They send what they read to Anthropic and OpenAI, as they always do.</li>
        <li>Checks you approve run on this Mac with your own access.</li>
      </ul>
      {folder.settings.length ? (
        <p className="rounded-[10px] alert px-4 py-3">This folder brings its own agent settings: <span className="code [overflow-wrap:anywhere]">{list(folder.settings)}</span>. They can run programs on this Mac without asking. Look at them first if someone else wrote this project.</p>
      ) : null}
      <div><Button disabled={!!busy} onClick={() => run("trust", { folder: folder.path })}>Trust {folder.name}</Button></div>
      <Trouble error={error} />
    </>
  );
}

function FirstVersion({ folder }: { folder: NonNullable<Info["folder"]> }) {
  const { run, busy, error } = useAction();
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  return (
    <form className="flex flex-col gap-4" onSubmit={(e) => { e.preventDefault(); run("first-version", { name, email }); }}>
      {folder.identity ? null : (
        <div className="grid grid-cols-[repeat(auto-fit,minmax(min(100%,220px),1fr))] gap-4">
          <Field label="Your name">{(id) => <input id={id} required value={name} autoComplete="name" onChange={(e) => setName(e.target.value)} className="w-full" />}</Field>
          <Field label="Your email" hint="Git writes both on every version. They stay in this project.">{(id) => <input id={id} required type="email" value={email} autoComplete="email" onChange={(e) => setEmail(e.target.value)} className="w-full" />}</Field>
        </div>
      )}
      <p className="text-soft">Every file is included, except what .gitignore lists and files that usually hold passwords, such as .env. Nothing is uploaded.</p>
      <div><Button type="submit" disabled={!!busy}>{busy ? "Saving…" : "Save a first version"}</Button></div>
      <Trouble error={error} />
    </form>
  );
}

/** Accounts, folder and trust. A new person starts here, and can come back from the header. */
export function Setup({ info, ready, choosing = false }: { info: Info; ready: boolean; choosing?: boolean }) {
  const { folder, accounts } = info;
  const signedIn = Object.values(accounts).some((a) => a.state === "in");
  return (
    <section className="flex flex-col">
      <Head title={ready ? "Folder and accounts" : "Set up Kodverk"} actions={ready ? <Button onClick={() => go("goal")}>Describe a goal</Button> : null}>{ready ? null : "Sign in, pick a folder and say that you trust it. Then your team can start."}</Head>
      <div aria-hidden="true" className="finish flat" />
      <div className="w pt-2 pb-12 [&>section:first-child]:border-t-0">
      <Section title="Accounts" about="Sign in to at least one. You sign in on their own website, and Kodverk never sees your password.">
        <AccountRow client="codex" account={accounts.codex} />
        <AccountRow client="claude" account={accounts.claude} />
      </Section>
      <Section title="Project folder" about="The project your agents will work in. Each one gets its own copy, so your files stay as they are until you merge.">
        <Folder key={String(choosing)} info={info} choosing={choosing} onDone={() => { if (choosing) go("setup"); }} />
      </Section>
      {folder ? (
        <Section title="Trust" about={folder.trusted ? "You can take this back later: open another folder, then remove this one from the list." : "Only trust a folder if you know where its files come from. Kodverk runs nothing in it before you do."}>
          <Trust folder={folder} />
        </Section>
      ) : null}
      {folder?.trusted && folder.first ? (
        <Section title="First version" about="Agents start from the last saved version of your project in Git, and this folder has none yet.">
          <FirstVersion folder={folder} />
        </Section>
      ) : null}
      {info.notion && signedIn ? (
        <Section title="Notion" about="Optional. Your manager and agents can read your notes, such as a game design document.">
          <NotionRow client="codex" link={info.notion.codex} signedIn={accounts.codex.state === "in"} />
          <NotionRow client="claude" link={info.notion.claude} signedIn={accounts.claude.state === "in"} />
          <p className="text-sm text-soft">You sign in on Notion's own page and choose the workspace there. Agents can open every page in it that you can open, and they ask you before they change one.</p>
          {ready && Object.values(info.notion).some((l) => l.state === "on") ? <div><Quiet className="-ml-2.5" onClick={() => go("agents")}>Choose which agents use Notion</Quiet></div> : null}
        </Section>
      ) : null}
      {folder?.open && !signedIn ? <p className="border-t border-line pt-5 text-soft">Your folder is ready. Sign in to Codex or Claude to continue.</p> : null}
      </div>
    </section>
  );
}
