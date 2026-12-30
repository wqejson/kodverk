import { Button } from "@/components/button";
import { type Ask, type State, go, useAction } from "./api";
import { Trouble } from "./parts";
import { Character } from "./pixels";

const WANTS: Record<Ask["what"], string> = {
  command: "wants to run a command outside its sandbox", file: "wants to change files outside its folder",
  network: "wants to connect to a website or server", notion: "wants to change something in Notion", other: "wants to use a tool it has no permission for",
};

/** What agents need the person's permission for. On every screen, because the agent waits until someone answers. */
export function Asks({ state }: { state: State }) {
  // Missing until a server from before this update restarts.
  return state.tasks.flatMap((t) => (t.asks ?? []).map((a) => <Card key={`${t.id}-${a.id}`} state={state} ask={a} task={t.id} title={t.title} />));
}

function Card({ state, ask, task, title }: { state: State; ask: Ask; task: string; title: string }) {
  const { run, busy, error } = useAction();
  const agent = state.agents.find((a) => a.id === ask.agent);
  const name = agent?.name ?? "An agent";
  const send = (choice: string) => run("answer", { task, ask: ask.id, choice });
  const says = `${name} ${ask.browser ? "wants to open its page in a browser" : WANTS[ask.what]}`;
  return (
    <section aria-label={says} className="alert enter w flex gap-x-6 gap-y-3 border-b border-line py-4 max-sm:flex-col">
      <Character agent={agent} pose="needs" zoom={4} className="-my-2 max-sm:hidden" />
      <div className="flex min-w-0 flex-1 flex-col gap-2.5">
        <div role="status">
          <h2 className="[overflow-wrap:anywhere]">{says}</h2>
          <button type="button" onClick={() => go("board", task)} className="mt-1 text-left underline-offset-2 [overflow-wrap:anywhere] hover:underline">For “{title}”. It waits for your answer.{ask.why ? ` Its reason: ${ask.why}` : ""}</button>
        </div>
        <pre tabIndex={0} aria-label="What it wants to do" className="code max-h-40 overflow-auto rounded-lg bg-sunk p-3 whitespace-pre-wrap [overflow-wrap:anywhere]">{ask.text}</pre>
        <p className="max-w-[90ch] text-sm text-mute">{ask.browser ? "The browser uses a separate, temporary profile, so it can't see your tabs or logins."
          : ask.what === "notion" ? "If you allow this, it changes your Notion right away. Discarding the task later doesn't undo it."
          : "If you allow this, it runs with your own access to this computer. Merging later doesn't undo it."}{ask.grave === false ? " “Allow all this session” says yes to every agent until you close Kodverk." : ""}</p>
        {ask.grave !== false && state.free ? <p className="text-sm font-medium">You allow everything this session, but this kind of step still needs your own yes.</p> : null}
        <Trouble error={error} />
        <div className="flex flex-wrap gap-2.5">
          <Button disabled={!!busy} onClick={() => send("once")}>Allow once</Button>
          {ask.grave === false ? <Button variant="outline" disabled={!!busy} onClick={() => send("session")}>Allow all this session</Button> : null}
          {ask.browser ? <Button variant="outline" disabled={!!busy} onClick={() => send("always")}>Always allow the browser for {name}</Button> : null}
          <Button variant="outline" disabled={!!busy} onClick={() => send("no")}>Don't allow</Button>
        </div>
      </div>
    </section>
  );
}
