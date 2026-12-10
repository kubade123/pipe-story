// 0.13 Stats on the phone: the PC computes the pages (the same answers as the desktop Stats
// page, `pipestory stats export`) and the phone keeps the last ones it received. This file
// turns "week of 2026-11-26" into the cached page and tells the page which neighbours it has.
import type { Period, StatsPage, StatsSource } from "$shared/stats/types";
import { statsPageFile, type StatsIndex } from "./phone";

/** The Stats page never waits longer than this (like the desktop's). */
export const STATS_TIMEOUT_MS = 20_000;

const utc = (d: string) => new Date(`${d}T12:00:00Z`);
const iso = (x: Date) => x.toISOString().slice(0, 10);

/** First day of the day / ISO week (Monday) / month holding `d`: the name of a cached page. */
export function periodStart(kind: Period, d: string): string {
  const x = utc(d);
  if (kind === "week") x.setUTCDate(x.getUTCDate() - ((x.getUTCDay() + 6) % 7));
  else if (kind === "month") x.setUTCDate(1);
  return iso(x);
}

export const pageKey = (kind: Period, d: string) => `${kind}.${periodStart(kind, d)}`;

/** Dates the phone has: used to switch off "earlier" / "later" where the next page is not here. */
export function trimNeighbours(page: StatsPage, index: StatsIndex): StatsPage {
  const have = (d: string | null) => (d && index.pages[page.period.kind]?.[periodStart(page.period.kind, d)] !== undefined ? d : null);
  return { ...page, period: { ...page.period, prev: have(page.period.prev), next: have(page.period.next) } };
}

/** Rejects after `ms` (the page shows its error box with "Try again"). */
export function within<T>(p: Promise<T>, ms = STATS_TIMEOUT_MS): Promise<T> {
  let timer: ReturnType<typeof setTimeout>;
  const late = new Promise<never>((_, rej) => { timer = setTimeout(() => rej(new Error("i18n:phone.stats.timeout")), ms); });
  return Promise.race([p, late]).finally(() => clearTimeout(timer));
}

/**
 * The page's source: answers from the cache, waiting for the first index (which may ask the
 * PC). `loadIndex` is what the screen keeps; a missing index is asked again on every try.
 */
export function cacheSource(getIndex: (retry: boolean) => Promise<StatsIndex | null>, read = statsPageFile): StatsSource {
  return {
    show: (period, date) => within((async () => {
      const index = await getIndex(true);
      if (!index) throw new Error("i18n:phone.stats.none");
      const d = date === "today" || !date ? index.today : date;
      const from = periodStart(period, d);
      if (index.pages[period]?.[from] === undefined) throw new Error("i18n:phone.stats.not_synced");
      const page = await read(`${period}.${from}`);
      return trimNeighbours(page, index);
    })()),
  };
}
