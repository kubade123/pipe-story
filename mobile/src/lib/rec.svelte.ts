// The voice note being recorded, for the whole app (B1): the Note screen and the tab bar's
// "recording" pill read it. The recording runs in the phone's foreground service, so leaving
// the Note screen never stops it; the time comes from the recorder itself (not a JS timer,
// which stalls with the screen off).
import { recordStatus, type RecStatus } from "./phone";

export const rec = $state({
  recording: false,
  elapsedMs: 0,
  maxMs: 600_000,
  /** a note the notification's Stop or the 10-minute limit saved (the Note screen shows it once) */
  saved: null as RecStatus["saved"],
});

let timer: ReturnType<typeof setInterval> | undefined;

export function applyRec(s: RecStatus): void {
  rec.recording = s.recording;
  rec.elapsedMs = s.elapsed_ms;
  rec.maxMs = s.max_ms || 600_000;
  if (s.saved) rec.saved = s.saved;
  if (rec.recording && !timer) timer = setInterval(() => void pollRec(), 1000);
  if (!rec.recording && timer) { clearInterval(timer); timer = undefined; }
}

/** Ask the phone now (app start, back from the background, after a tap). */
export async function pollRec(): Promise<void> {
  try {
    applyRec(await recordStatus());
  } catch {
    /* an older app or no phone: nothing is recording */
  }
}

export const mmss = (s: number) => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, "0")}`;
