// Moment library (PRD M3): filtering, search, "on this day" and paging for the Moments page.
// Pure functions over the list `pipestory moments list` returns (newest first).
import type { Moment, MomentKind } from "./types";

export const KINDS: MomentKind[] = ["best", "funny", "comeback", "late_night", "gaming", "learned", "starred"];
/** how many cards the page draws at once; "Show more" adds another page (keeps a year of data fast) */
export const PAGE = 48;

export interface Filters {
  kind?: MomentKind | "";
  /** "YYYY-MM" */
  month?: string;
  q?: string;
  starredOnly?: boolean;
  showDiscarded?: boolean;
}

const fold = (s: string) => s.toLowerCase().normalize("NFKD").replace(/[̀-ͯ]/g, "");

/** newest first: the day, then the start time */
export const byNewest = (a: Moment, b: Moment) => (a.story_date === b.story_date ? b.start.localeCompare(a.start) : b.story_date.localeCompare(a.story_date));

/** Discarded moments are hidden unless asked for. The text search looks at title and caption (accents and case ignored). */
export function filterMoments(list: Moment[], f: Filters = {}): Moment[] {
  const words = fold(f.q ?? "").split(/\s+/).filter(Boolean);
  return list
    .filter((m) => {
      if (m.state === "discarded" && !f.showDiscarded) return false;
      if (f.starredOnly && m.state !== "starred") return false;
      if (f.kind && m.kind !== f.kind) return false;
      if (f.month && !m.story_date.startsWith(f.month)) return false;
      if (words.length) {
        const hay = fold(`${m.title} ${m.caption}`);
        if (!words.every((w) => hay.includes(w))) return false;
      }
      return true;
    })
    .sort(byNewest);
}

/** The months that have moments, newest first ("YYYY-MM"), for the month filter. */
export function monthsOf(list: Moment[]): string[] {
  return [...new Set(list.filter((m) => m.state !== "discarded").map((m) => m.story_date.slice(0, 7)))].sort().reverse();
}

/** Moments from this calendar day in an earlier year (`today` is "YYYY-MM-DD"), oldest year last; with how many years ago. */
export function onThisDay(list: Moment[], today: string): { moment: Moment; yearsAgo: number }[] {
  const md = today.slice(5);
  const y = Number(today.slice(0, 4));
  return list
    .filter((m) => m.state !== "discarded" && m.story_date.slice(5) === md && Number(m.story_date.slice(0, 4)) < y)
    .sort(byNewest)
    .map((moment) => ({ moment, yearsAgo: y - Number(moment.story_date.slice(0, 4)) }));
}

/** The first picture a card shows: its first photo (the owner's own come first by the pipeline's order). */
export const coverOf = (m: Moment) => {
  const x = m.media.find((x) => x.type === "photo");
  return x && x.type === "photo" ? x.photo : null;
};
