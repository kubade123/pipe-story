// Synced transcript helpers (pure, unit-tested): which word is being spoken at time t.
import type { TranscriptParagraph, TranscriptWord } from "./types";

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

const SENTENCE_END = /[.!?…。]+["')\]]*$/;
// the same rules as pipeline/pipestory/transcript.py `paragraphs` (the phone builds them itself)
const HARD_PAUSE = 2.0, SOFT_PAUSE = 0.8, MAX_WORDS = 70, MIN_WORDS = 6;

/** Readable paragraphs ({start, end, first, last} word index range, inclusive). */
export function paragraphsOf(words: TranscriptWord[]): TranscriptParagraph[] {
  const out: TranscriptParagraph[] = [];
  let first = 0;
  words.forEach((w, i) => {
    const last = i === words.length - 1;
    const gap = last ? 0 : words[i + 1].start - w.end;
    const n = i - first + 1;
    const eos = SENTENCE_END.test(w.w);
    if (last || (n >= MIN_WORDS && (gap >= HARD_PAUSE || (eos && (gap >= SOFT_PAUSE || n >= MAX_WORDS))))) {
      out.push({ start: words[first].start, end: w.end, first, last: i });
      first = i + 1;
    }
  });
  return out;
}
