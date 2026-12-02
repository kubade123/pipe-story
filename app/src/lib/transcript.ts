// Synced transcript helpers (pure, unit-tested): which word is being spoken at time t.
import type { TranscriptWord } from "./types";

/** Index of the last word that started at or before `t`; -1 before the first. Binary search. */
export function wordIndexAt(words: TranscriptWord[], t: number): number {
  let lo = 0;
  let hi = words.length;
  while (lo < hi) {
    const mid = (lo + hi) >> 1;
    if (words[mid].start <= t) lo = mid + 1;
    else hi = mid;
  }
  return lo - 1;
}

/** Highlight only while the word is (about to be) spoken: after a long silence nothing is lit. */
export function activeWord(words: TranscriptWord[], t: number, hold = 1.5): number {
  const i = wordIndexAt(words, t);
  return i >= 0 && t <= words[i].end + hold ? i : -1;
}

/** Seek time for a word: a hair early so the word is not clipped. */
export const seekTime = (w: TranscriptWord) => Math.max(0, w.start - 0.05);
