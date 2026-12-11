// Command palette (Ctrl+K): fuzzy ranking. Pure, so it is unit tested (test/palette.test.ts).
// Every word you type must match somewhere in an item (its label first, then its extra
// keywords): a word at the start of a word beats a word inside one, which beats letters
// that only appear in order ("rn" finds "Run now").

export type PaletteGroup = "go" | "episode" | "settings" | "action" | "hit";

export interface PaletteItem {
  id: string;
  group: PaletteGroup;
  label: string;
  /** small grey text after the label (a date, a snippet) */
  hint?: string;
  /** extra words that also match (other language, dates, synonyms) */
  keywords?: string;
  icon?: string;
  /** the shortcut shown on the right, if any */
  keys?: string;
  run: () => void;
}

/** lower case, no accents, single spaces */
export function fold(s: string): string {
  return s.normalize("NFD").replace(/[̀-ͯ]/g, "").toLowerCase().replace(/\s+/g, " ").trim();
}

/** How well one word matches a text: 0 = not at all, higher is better. */
export function wordScore(word: string, text: string): number {
  if (!word) return 1;
  if (text === word) return 100;
  const at = text.indexOf(word);
  if (at === 0) return 90;
  if (at > 0) {
    const before = text[at - 1];
    return /[\s\-_./:·,(]/.test(before) ? 80 : 60 - Math.min(at, 20) / 2;
  }
  // letters in order, as close together as possible (and not spread over a long text); never for
  // numbers, where "12-10" must not find "2026-12-08"
  if (/\d/.test(word)) return 0;
  let i = 0;
  let first = -1;
  let last = -1;
  for (let j = 0; j < text.length && i < word.length; j++) {
    if (text[j] === word[i]) {
      if (first < 0) first = j;
      last = j;
      i++;
    }
  }
  if (i < word.length || word.length < 2) return 0;
  const span = last - first + 1;
  if (span > word.length * 2) return 0; // spread out over a long text: not a match
  return Math.max(1, 30 - (span - word.length) * 2 - first / 2);
}

/** Score of a query for an item; 0 = no match. Label counts double over keywords. */
export function itemScore(query: string, item: Pick<PaletteItem, "label" | "keywords" | "hint">): number {
  const q = fold(query);
  if (!q) return 1;
  const label = fold(item.label);
  const extra = fold(`${item.keywords ?? ""} ${item.hint ?? ""}`);
  let total = 0;
  for (const w of q.split(" ")) {
    const a = wordScore(w, label) * 2;
    const b = wordScore(w, extra);
    const best = Math.max(a, b);
    if (best <= 0) return 0;
    total += best;
  }
  // a short label that is the whole query wins over a long one that merely contains it
  if (label === q) total += 50;
  return total;
}

const GROUP_ORDER: PaletteGroup[] = ["go", "action", "episode", "settings", "hit"];

/** The items that match, best first (ties keep their given order); no query = every item, grouped. */
export function rank(items: PaletteItem[], query: string, limit = 50): PaletteItem[] {
  const q = fold(query);
  if (!q) {
    return [...items]
      .map((it, i) => [it, i] as const)
      .sort((a, b) => GROUP_ORDER.indexOf(a[0].group) - GROUP_ORDER.indexOf(b[0].group) || a[1] - b[1])
      .map(([it]) => it)
      .slice(0, limit);
  }
  return items
    .map((it, i) => ({ it, i, s: itemScore(q, it) }))
    .filter((x) => x.s > 0)
    .sort((a, b) => b.s - a.s || a.i - b.i)
    .map((x) => x.it)
    .slice(0, limit);
}

/** The Settings sections, in the order Settings shows them (Settings.svelte TABS). */
export const SETTINGS_SECTIONS = ["profile", "storytellers", "privacy", "capture", "music", "phone", "ai", "storage", "app", "advanced"] as const;
