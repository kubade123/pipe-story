// M7: mode pages through the pipeline CLI (built on first open, then cached;
// the CLI lays the owner's decisions over the cached page).
import { cli } from "../api";
import type { ModeId, ModePage, PageMode, Rollup, ReviewCard } from "./types";

interface Failure { ok: false; message: string }
function fail<T>(r: T | Failure): T {
  if (r && typeof r === "object" && (r as Failure).ok === false) throw new Error((r as Failure).message || "failed");
  return r as T;
}

// A page opened once is kept for a minute, so flipping between tabs is instant. Anything the owner
// changes (a decision, an answer, a rewrite) drops it.
const TTL_MS = 60_000;
const memo = new Map<string, { at: number; page: ModePage }>();
export const forgetModePages = () => memo.clear();

export async function modeShow(date: string, mode: PageMode): Promise<ModePage> {
  const key = `${date}/${mode}`;
  const hit = memo.get(key);
  if (hit && Date.now() - hit.at < TTL_MS) return hit.page;
  // `peek` only reads files, so it never waits for a build that holds the database; `show` builds
  // (the first open of a page, or after the day was rebuilt).
  const peeked = fail((await cli<ModePage | null | Failure>(["mode", "peek", "--date", date, "--mode", mode])).data);
  const page = peeked ?? fail((await cli<ModePage | Failure>(["mode", "show", "--date", date, "--mode", mode])).data);
  memo.set(key, { at: Date.now(), page });
  return page;
}
export const modeRegenerate = async (date: string, mode: PageMode) => {
  forgetModePages();
  return fail((await cli<ModePage | Failure>(["mode", "regenerate", "--date", date, "--mode", mode])).data);
};
export const modeList = async (date: string) => (await cli<{ date: string; modes: ModeId[] }>(["mode", "list", "--date", date])).data.modes;

export interface Edits { title?: string; summary?: string; skills?: string[] }
export const portfolioDecide = async (date: string, id: string, decision: "confirm" | "reject" | "undo", edits?: Edits) => {
  forgetModePages();
  return fail((await cli<{ ok: true; entry: Record<string, unknown>; confirmed_total: number } | Failure>(
    ["portfolio", "decide", "--date", date, "--id", id, "--decision", decision, ...(edits ? ["--stdin"] : [])],
    edits ? JSON.stringify(edits) : undefined,
  )).data);
};
export const portfolioRollup = async (kind: "week" | "month", key: string) =>
  fail((await cli<Rollup | Failure>(["portfolio", "rollup", `--${kind}`, key])).data);
export const learnerAnswer = async (card: string, result: "remembered" | "forgot" | "skip", on: string) => {
  forgetModePages();
  return fail((await cli<{ ok: true; card: ReviewCard } | Failure>(["learner", "answer", "--card", card, "--result", result, "--on", on])).data);
};
