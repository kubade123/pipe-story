// 0.9 shell: pure helpers for the feed, the Cast list, search and the week chart
// (unit-tested in test/feed.test.ts). Input: the episode index (newest first).
import { BUILTIN_VOICES, type IndexEntry, type Role } from "./types";

export interface CastEntry {
  cast_id: string;
  name: string;
  /** the role it has most often */
  role: Role;
  /** number of episodes it appears in */
  episodes: number;
  /** it appears in the newest episode */
  fresh: boolean;
}

/** Recurring cast across the index, most episodes first (ties: newest first). */
export function castOf(index: IndexEntry[], limit = 0): CastEntry[] {
  const by = new Map<string, CastEntry & { roles: Map<Role, number>; last: number }>();
  index.forEach((e, i) => {
    for (const c of e.cast ?? []) {
      if (!c.cast_id || c.role === "hero") continue;
      let x = by.get(c.cast_id);
      if (!x) by.set(c.cast_id, (x = { cast_id: c.cast_id, name: c.name, role: c.role, episodes: 0, fresh: false, roles: new Map(), last: i }));
      x.episodes += 1;
      x.roles.set(c.role, (x.roles.get(c.role) ?? 0) + 1);
      if (i === 0) x.fresh = true;
    }
  });
  const out = [...by.values()]
    .map((x) => ({ ...x, role: [...x.roles.entries()].sort((a, b) => b[1] - a[1])[0][0] }))
    .sort((a, b) => b.episodes - a.episodes || a.last - b.last || a.name.localeCompare(b.name))
    .map(({ cast_id, name, role, episodes, fresh }) => ({ cast_id, name, role, episodes, fresh }));
  return limit ? out.slice(0, limit) : out;
}

/** Episodes a cast member appears in. */
export function episodesWith(index: IndexEntry[], castId: string): IndexEntry[] {
  return index.filter((e) => (e.cast ?? []).some((c) => c.cast_id === castId));
}

/** Search episodes by title, dek, storyteller, date label and cast (all words must match). */
export function searchEpisodes(index: IndexEntry[], query: string): IndexEntry[] {
  const words = query.toLowerCase().split(/\s+/).filter(Boolean);
  if (!words.length) return [];
  return index.filter((e) => {
    const hay = [e.title, e.dek, e.date_label, e.soul_name, e.voice, `${e.episode_no}`, ...(e.cast ?? []).map((c) => c.name)].join(" ").toLowerCase();
    return words.every((w) => hay.includes(w));
  });
}

/** A snippet cut into pieces, the ones that match a search word marked (for <mark>). */
export function highlight(text: string, query: string): { text: string; hit: boolean }[] {
  const words = [...new Set(query.toLowerCase().split(/\s+/).filter(Boolean))].map((w) => w.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"));
  if (!words.length) return [{ text, hit: false }];
  return text.split(new RegExp(`(${words.join("|")})`, "i")).filter(Boolean).map((p) => ({ text: p, hit: words.some((w) => new RegExp(`^${w}$`, "i").test(p)) }));
}

/** Monday of the ISO week of `iso` (YYYY-MM-DD, local calendar). */
export function weekStart(iso: string): string {
  const d = new Date(`${iso}T12:00:00Z`);
  const dow = (d.getUTCDay() + 6) % 7;
  d.setUTCDate(d.getUTCDate() - dow);
  return d.toISOString().slice(0, 10);
}

/** An episode's id (0.17): the day, plus `-pN` for the day's later episodes. */
export const eid = (e: Pick<IndexEntry, "id" | "story_date">): string => e.id ?? e.story_date;

/** The day an episode id belongs to. */
export const dayOf = (id: string): string => id.slice(0, 10);

/** The episodes of one day, first to last. */
export function dayEpisodes(index: IndexEntry[], day: string): IndexEntry[] {
  return index.filter((e) => e.story_date === day).sort((a, b) => (a.part ?? 1) - (b.part ?? 1));
}

/** The 7 days (Mon..Sun) of the week containing `iso`, with that day's minutes on screen. */
export function weekBars(index: IndexEntry[], iso: string): { date: string; min: number | null; quiet: boolean }[] {
  const start = new Date(`${weekStart(iso)}T12:00:00Z`);
  const by = new Map<string, { min: number; quiet: boolean }>();
  for (const e of index) {  // a day with several episodes: the minutes add up
    const was = by.get(e.story_date);
    by.set(e.story_date, { min: (was?.min ?? 0) + (e.screen_min ?? 0), quiet: (was?.quiet ?? true) && !!e.quiet_day });
  }
  return Array.from({ length: 7 }, (_, i) => {
    const d = new Date(start);
    d.setUTCDate(start.getUTCDate() + i);
    const key = d.toISOString().slice(0, 10);
    const e = by.get(key);
    return { date: key, min: e ? e.min : null, quiet: !!e?.quiet };
  });
}

/** ISO week number and year of a date: [year, week]. */
export function isoWeek(iso: string): [number, number] {
  const d = new Date(`${iso}T12:00:00Z`);
  const day = (d.getUTCDay() + 6) % 7;
  d.setUTCDate(d.getUTCDate() - day + 3);
  const year = d.getUTCFullYear();
  const first = new Date(Date.UTC(year, 0, 4));
  return [year, 1 + Math.round(((d.getTime() - first.getTime()) / 86400000 - 3 + ((first.getUTCDay() + 6) % 7)) / 7)];
}

/** Episodes of the same ISO week as `iso`, oldest first (the reader's season column). */
export function sameWeek(index: IndexEntry[], iso: string): IndexEntry[] {
  const w = weekStart(iso);
  return index.filter((e) => weekStart(e.story_date) === w).sort((a, b) => a.story_date.localeCompare(b.story_date));
}

/** Avatar letters and color class of a storyteller: built-ins by voice, souls by name. */
export function storytellerMark(voice: string, name?: string | null): { letters: string; cls: string } {
  if ((BUILTIN_VOICES as readonly string[]).includes(voice)) return { letters: voice[0].toUpperCase(), cls: `v-${voice}` };
  const words = (name || voice).split(/[\s-]+/).filter(Boolean);
  const letters = (words.length > 1 ? words[0][0] + words[1][0] : (words[0] ?? "?").slice(0, 2)).toUpperCase();
  return { letters, cls: "v-custom" };
}

/** About 230 words a minute; at least 1. */
export function readMinutes(texts: string[]): number {
  const words = texts.join(" ").split(/\s+/).filter(Boolean).length;
  return Math.max(1, Math.round(words / 230));
}
