// Background work you can see: every long job (transcribe, build or regenerate an
// episode, retime, sync, export…) is listed here as queued / running (with a % or a
// step) / done / failed (with the reason). The header pill and the toasts read this;
// an item being worked on asks `jobFor(key)` to show "Transcribing… 40%" inline.
import { t } from "./i18n.svelte";

export type JobState = "queued" | "running" | "done" | "failed";
export interface Job {
  id: number;
  label: string;
  key: string; // what it works on, e.g. "note:<id>"; "" when it is not tied to one item
  state: JobState;
  pct: number | null;
  step: string;
  error: string;
  at: number;
}

export const jobs = $state<{ list: Job[]; toasts: Job[] }>({ list: [], toasts: [] });
let next = 1;

/** Finished jobs stay in the list for a while, then drop out. */
const KEEP_MS = 60_000;
const TOAST_MS = 6_000;

export const activeJobs = () => jobs.list.filter((j) => j.state === "queued" || j.state === "running");
export const jobFor = (key: string): Job | undefined => (key ? jobs.list.find((j) => j.key === key && (j.state === "queued" || j.state === "running")) : undefined);

/** "Transcribing… 40%" style text of a job. */
export function jobText(j: Job): string {
  const tail = j.state === "failed" ? j.error : j.pct != null ? `${Math.round(j.pct)}%` : j.step;
  return tail ? `${j.label} · ${tail}` : j.label;
}

export interface JobHandle {
  progress(e: { pct?: number | null; step?: string }): void;
  done(): void;
  fail(reason: unknown): void;
}

export function startJob(label: string, key = "", state: JobState = "running"): JobHandle {
  const j: Job = $state({ id: next++, label, key, state, pct: null, step: "", error: "", at: Date.now() });
  jobs.list.unshift(j);
  const finish = (s: JobState) => {
    if (j.state === "done" || j.state === "failed") return;
    j.state = s;
    j.at = Date.now();
    jobs.toasts.push(j);
    setTimeout(() => dismissToast(j.id), s === "failed" ? TOAST_MS * 2 : TOAST_MS);
    setTimeout(() => { jobs.list = jobs.list.filter((x) => x.id !== j.id); }, KEEP_MS);
  };
  return {
    progress(e) {
      if (j.state === "queued") j.state = "running";
      if (e.pct != null) j.pct = Math.max(0, Math.min(100, e.pct));
      if (e.step) j.step = e.step;
    },
    done: () => finish("done"),
    fail(reason) {
      j.error = String(reason instanceof Error ? reason.message : reason).slice(0, 200);
      finish("failed");
    },
  };
}

export function dismissToast(id: number) {
  jobs.toasts = jobs.toasts.filter((x) => x.id !== id);
}
export function dismissJob(id: number) {
  jobs.list = jobs.list.filter((x) => x.id !== id);
  dismissToast(id);
}

/** Names the job from the pipeline arguments: [label, key]. */
export function describeArgs(args: string[]): [string, string] {
  const [a, b] = args;
  const val = (flag: string) => { const i = args.indexOf(flag); return i >= 0 ? args[i + 1] ?? "" : ""; };
  if (a === "notes" && b === "process") {
    const re = val("--retime");
    return re ? [t("ui.jobs.retime"), `note:${re}`] : [t("ui.jobs.transcribe"), `notes:${val("--date")}`];
  }
  if (a === "new-episode") return [t("ui.jobs.new_episode"), "new-episode"];
  if (a === "voice") return [t("ui.jobs.voice_setup"), "voice-setup"];
  if (a === "export") return [t("ui.jobs.export"), "export"];
  if (a === "regenerate" || a === "run") return [t("ui.jobs.episode"), `episode:${val("--date")}`];
  if (a === "sync" || a === "companion") return [t("ui.jobs.sync"), "sync"];
  return [t("ui.jobs.generic", { cmd: args.slice(0, 2).join(" ") }), ""];
}

/** Wraps a pipeline call. `delayMs` > 0: only shows the job when it takes longer than that. */
export async function trackJob<T>(args: string[], run: (h: JobHandle) => Promise<T>, delayMs = 0): Promise<T> {
  const [label, key] = describeArgs(args);
  const ref: { h: JobHandle | null } = { h: null };
  let timer: ReturnType<typeof setTimeout> | undefined;
  const open = () => { ref.h = startJob(label, key); };
  if (delayMs > 0) timer = setTimeout(open, delayMs); else open();
  const hh: JobHandle = {
    progress: (e) => ref.h?.progress(e),
    done: () => ref.h?.done(),
    fail: (r) => ref.h?.fail(r),
  };
  try {
    const r = await run(hh);
    clearTimeout(timer);
    ref.h?.done();
    return r;
  } catch (e) {
    clearTimeout(timer);
    if (!ref.h) open();
    ref.h?.fail(e);
    throw e;
  }
}
