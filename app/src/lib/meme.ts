// Meme card (PRD F1): layout of the top/bottom text and the PNG of the drawn card.
// The words come from the pipeline (`pipestory moments meme`), already fact-checked; the
// checks here only decide what can be drawn (length, letters), never what is true.
import { wrap } from "./poster";

export const MEME_W = 800;
export const MEME_H = 800;
export const MEME_MAX_CHARS = 48;

/** Text as drawn: meme capitals, one line of space, nothing control-like, at most 48 characters. */
export function memeText(s: string | null | undefined): string {
  // eslint-disable-next-line no-control-regex
  return (s ?? "").replace(/[\u0000-\u001f<>]/g, " ").replace(/\s+/g, " ").trim().slice(0, MEME_MAX_CHARS).toLocaleUpperCase();
}

/** A text block's lines and size: the biggest size at which it fits `width` in at most `maxLines` lines. */
export function memeLines(text: string, width = MEME_W - 60, maxLines = 3): { size: number; lines: string[] } {
  const t = memeText(text);
  for (let size = 72; size >= 30; size -= 4) {
    const chars = Math.floor(width / (size * 0.62));
    const lines = wrap(t, chars, maxLines + 1);
    if (lines.length <= maxLines && lines.every((l) => l.length <= chars + 1)) return { size, lines };
  }
  return { size: 30, lines: wrap(t, Math.floor(width / (30 * 0.62)), maxLines) };
}

/** The first picture that may be shown as it is: `safe` is the pipeline's per-picture answer; none = a plain background. */
export function pickMemePhoto<T extends { shot_id?: string; photo_id?: string; beat_id: string; image?: string | null }>(photos: T[], safe: Record<string, boolean>): T | null {
  return photos.find((p) => p.image && safe[p.shot_id ?? p.photo_id ?? p.beat_id] === true) ?? null;
}

/** True when the words are something the card can carry (both lines, none empty). */
export const memeReady = (top: string, bottom: string) => memeText(top).length >= 2 && memeText(bottom).length >= 2;
