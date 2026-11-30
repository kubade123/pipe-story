// 0.9: what the feed rows show besides the index: proud stars (stars.json via the
// pipeline), saved episodes (this PC only: a reading list, kept in the webview) and
// how many notes each day has (`notes list --days N`).
import { notesListDays, setStar, shelfList, type ShelfItem } from "./api";

const SAVED_KEY = "pipestory.saved";

function loadSaved(): string[] {
  try {
    return JSON.parse(localStorage.getItem(SAVED_KEY) || "[]") as string[];
  } catch {
    return [];
  }
}

export const library = $state({
  /** every star: episode stars have beat_id null */
  shelf: [] as ShelfItem[],
  saved: loadSaved(),
  notes: {} as Record<string, number>,
});

/** Dates with an episode star or an act star. */
export function starredDates(): Set<string> {
  return new Set(library.shelf.map((s) => s.date));
}

export function episodeStarred(date: string): boolean {
  return library.shelf.some((s) => s.date === date && !s.beat_id);
}

export async function refreshLibrary(days = 60): Promise<void> {
  const [shelf, notes] = await Promise.all([
    shelfList().catch(() => library.shelf),
    notesListDays(days).catch(() => null),
  ]);
  library.shelf = shelf;
  if (notes) {
    const counts: Record<string, number> = {};
    for (const n of notes.notes) counts[n.story_date] = (counts[n.story_date] ?? 0) + 1;
    library.notes = counts;
  }
}

export async function starEpisode(date: string, on: boolean): Promise<void> {
  await setStar(date, null, on);
  library.shelf = await shelfList().catch(() => library.shelf);
}

export function saveEpisode(date: string, on: boolean): void {
  library.saved = on ? [...new Set([date, ...library.saved])] : library.saved.filter((d) => d !== date);
  try {
    localStorage.setItem(SAVED_KEY, JSON.stringify(library.saved));
  } catch {
    /* storage may be unavailable: the list lasts until the app closes */
  }
}
