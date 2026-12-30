import { PLAN, type Problem, type State, type Task, count, list, outText, quiet, usable } from "./api";

/** What an agent says is not done yet. Some write "none". */
export const left = (t: Task) => (t.remaining && !/^(none|nothing)\b/i.test(t.remaining) ? t.remaining : "");

export interface Advice { kind: "safe" | "fix" | "yours" | "unsure" | "read"; title: string; why: string; note: string }

export const isMinor = (p: Problem) => p.weight === "minor";
const toFix = (problems: Problem[]) => problems.map((p) => `- ${p.file ? `${p.file}: ` : ""}${p.problem} ${p.fix}`).join("\n");

/** What to do with a finished task, and why. The note asks its agent for the fix. */
export function advice(t: Task): Advice {
  const r = t.review, name = r ? PLAN[r.client] : "";
  const must = r?.problems.filter((p) => !isMinor(p)) ?? [], minor = r?.problems.filter(isMinor) ?? [];
  const failed = t.results.filter((x) => !x.ok && !x.missing), missing = t.results.filter((x) => x.missing);
  const passed = t.results.length ? `${t.results.length === 1 ? "The check" : "Every check"} passed` : "";
  const who = t.spans[t.spans.length - 1]?.name ?? "The agent";
  if (failed.length || must.length || left(t)) {
    // Asking for the same thing again would only cost limit, so there is no button for it.
    const why = !(failed.length || must.length) ? `${who} says that something is left which it could not finish.`
      : t.stuck === "unchanged" ? `${who} looked at it again and changed no files, so the same request would most likely end the same way.`
      : t.stuck === "again" ? "Two rounds of fixes did not solve it, so a third one would most likely end the same way." : "";
    if (why) return { kind: "yours", title: "This one is your call", why: `${why} ${t.nothing ? "Accept it as it is" : "Merge it as it is"}, or ask for changes in your own words.`, note: "" };
  }
  if (failed.length || must.length) {
    const why = [failed.length ? `${count(failed.length, "check")} failed.` : "",
      must.length ? `${name} found ${count(must.length, "problem")}${r?.state === "skipped" ? " and could not check the fixes" : ""}.` : ""];
    const note = [failed.length ? `These checks failed. Fix the cause:\n${failed.map((x) => `$ ${x.command}\n${x.tail.slice(-1500)}`).join("\n")}` : "",
      must.length ? `Fix these problems from the review:\n${toFix(must)}` : ""];
    return { kind: "fix", title: "Fix this first", why: why.filter(Boolean).join(" "), note: note.filter(Boolean).join("\n") };
  }
  if (t.nothing) return { kind: "read", title: "Ready to read", why: "This task changed no files, so there is nothing to merge.", note: "" };
  if (r?.state !== "ok") {
    const why = r ? r.summary : "No other model read these changes.";
    return { kind: "unsure", title: "Not reviewed", why: `${why} ${missing.length ? "A check could not run either." : passed ? `${passed}, but look at the changes yourself.` : "No checks ran, so look at the changes yourself."}`, note: "" };
  }
  const note = minor.length ? `Fix these minor points from the review:\n${toFix(minor)}` : "";
  const found = minor.length ? `${name} found nothing that must be fixed, only ${count(minor.length, "minor point")}` : `${name} found no problems`;
  if (missing.length) return { kind: "unsure", title: "Not fully checked", why: `${found}, but ${count(missing.length, "check")} could not run.`, note };
  return { kind: "safe", title: "Safe to merge", why: passed ? `${passed} and ${found}.` : `${found}. This task had no checks to run.`, note };
}

/** A finished task with something wrong or unknown, which must not look like the others. */
export const alarming = (t?: Task) => t?.state === "review" && (advice(t).kind === "fix" || t.results.some((r) => !r.ok));

/** What is happening with a task, in one sentence. */
export function sentence(state: State, t: Task) {
  const agent = state.agents.find((a) => a.id === t.agent);
  const who = agent?.name ?? "Its agent";
  const before = t.spans.filter((s) => s.agent !== t.agent).pop();
  switch (t.state) {
    case "merged": return t.nothing ? "Done" : `Merged into ${t.base}`;
    case "review": { const { title, why } = advice(t); return `${title}. ${why}`; }
    case "working": if (t.retry) return `The connection was lost. ${t.reviewing ? "The review" : who} tries again by itself`;
      if (quiet(state, t)) return `${who} has shown no step for ${quiet(state, t)} minutes. If it looks stuck, stop it and press Continue`;
      return t.reviewing ? `${PLAN[t.reviewing]} is reviewing the work` : t.checking ? "Kodverk is checking the work" : `${who} is working on it${before ? `, continuing from ${before.name}` : ""}`;
    case "limit": return agent && state.blocked[agent.client] ? `${outText(state, agent.client)}. Its work is saved.` : `${who} can continue. Its work is saved.`;
    case "stopped": case "closed": return `${t.stop?.text ?? "Stopped."}`;
    case "failed": return `${who} could not finish. Its work is saved.`;
    case "outside": return "It also changed files that are not part of this task";
    case "waiting": return `${who} starts after you merge ${list(t.waits.map((id) => state.tasks.find((x) => x.id === id)?.title ?? id))}`;
    default:
      if (agent && !usable(state, agent)) return agent.on ? `${outText(state, agent.client)}. Change the agent to continue.` : `${who} is off. Change the agent to continue.`;
      if (t.holder) return `Waits until you merge ${state.tasks.find((x) => x.id === t.holder)?.title ?? t.holder}, which changes the same files`;
      return t.asked ? `${who} will make your changes` : before ? `${who} takes over next` : `${who} is up next`;
  }
}

/** Where a finished task stands, as the title of its review. */
export function verdict(t: Task) {
  if (t.state === "merged") return t.nothing ? "Done" : `Merged into ${t.base}`;
  const say = advice(t);
  if (say.kind !== "fix") return say.title;
  const n = t.results.filter((r) => !r.ok && !r.missing).length + (t.review?.problems.filter((p) => !isMinor(p)).length ?? 0);
  return `Fix ${n === 1 ? "one thing" : `${n} things`} ${t.nothing ? "first" : "before you merge"}`;
}

/** A task that stopped before it was finished. */
export const HALTED = ["stopped", "closed", "failed", "limit", "outside"];

/** How a group of tasks stands, such as "1 merged, 2 running". */
export function tally(tasks: Task[]) {
  const n = (...states: string[]) => tasks.filter((t) => states.includes(t.state)).length;
  return ([[n("merged"), "merged"], [n("review"), "to review"], [n("working"), "running"], [n("queued", "waiting"), "waiting to start"], [n(...HALTED), "stopped"]] as const)
    .filter(([many]) => many).map(([many, what]) => `${many} ${what}`).join(", ");
}

/** The tasks that have a lane. Finished rounds of a long goal live in its conversation, so only the latest one and open work are here. */
export function onTrack(state: State, focus = "") {
  const latest = [...state.goal.turns].reverse().find((t) => t.state === "started")?.drafts.map((d) => d.task) ?? [];
  return state.tasks.filter((t) => t.state !== "merged" || latest.includes(t.id) || t.id === focus);
}

/** The steps every task runs through, and where they are on the track, in percent. They come from what the engine does, never from an estimate. */
export const STEPS = [["Writing", 20], ["Checks", 45], ["Second look", 68], ["Your review", 91]] as const;

/** How far a task is on the track. A task that goes back for a fix also goes back here. */
export function place(t: Task) {
  if (t.state === "merged") return 100;
  if (t.state === "review") return STEPS[3][1];
  if (t.reviewing) return STEPS[2][1];
  if (t.checking) return STEPS[1][1];
  return t.spans.length || t.state === "working" ? STEPS[0][1] : 4;
}

/** The few words beside a runner. "need" marks what waits for the person. */
export function shout(state: State, t: Task, lane: (id: string) => number): { text: string; need: boolean } {
  const agent = state.agents.find((a) => a.id === t.agent);
  const who = agent?.name ?? "Its agent";
  const before = t.spans.filter((s) => s.agent !== t.agent).pop();
  const lanes = (ids: string[]) => {
    const known = ids.map(lane).filter((n) => n > 0);
    return known.length ? `${known.length === 1 ? "lane" : "lanes"} ${list(known.map(String))}` : "an earlier task";
  };
  const say = (text: string, need = false) => ({ text, need });
  switch (t.state) {
    case "merged": return say(t.nothing ? "Done" : `Merged into ${t.base}`);
    case "review": return say(t.nothing ? "Ready to read" : { fix: "Needs a fix first", yours: "Needs your decision", safe: "Safe to merge", unsure: "Ready for your review", read: "Ready to read" }[advice(t).kind], true);
    case "working": {
      if (t.asks?.length) return say(`${who} asks for permission`, true);
      if (t.retry) return say("Connection lost, trying again");
      if (quiet(state, t)) return say(`No step for ${quiet(state, t)} minutes`, true);
      if (t.reviewing) return say(`${PLAN[t.reviewing]} is reading it`);
      if (t.checking) return say("Running its checks");
      return say(before ? `Took over from ${before.name}` : "Working on it");
    }
    case "limit": return say(agent && state.blocked[agent.client] ? outText(state, agent.client) : "Can continue", true);
    case "stopped": case "closed": return say("Stopped, nothing is lost", true);
    case "failed": return say("Could not finish", true);
    case "outside": return say("Changed files outside its task", true);
    case "waiting": return say(`Starts when you merge ${lanes(t.waits)}`);
    default:
      if (agent && !usable(state, agent)) return say(agent.on ? outText(state, agent.client) : `${who} is off`, true);
      if (t.holder) return say(`Waits for ${lanes([t.holder])}, which changes the same files`);
      return say(t.asked ? "Makes your changes next" : before ? "Takes over next" : "Up next");
  }
}
