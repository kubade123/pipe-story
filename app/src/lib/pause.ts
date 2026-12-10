// 0.16 Pause for PC + phone: what the banner, Health and the tray say about each side.
import { fmtWhen, t } from "./i18n.svelte";
import type { CollectorState } from "./settings-types";

export type PauseScope = "both" | "pc" | "phone";
export const SCOPES: PauseScope[] = ["both", "pc", "phone"];

export const anyPaused = (c: CollectorState | null | undefined) => Boolean(c?.paused || c?.phone_paused);

function side(who: "pc" | "phone", paused: boolean | undefined, until: string | null | undefined): string {
  if (!paused) return t(`ui.pause.${who}_on`);
  return until ? t(`ui.pause.${who}_until`, { time: fmtWhen(until) }) : t(`ui.pause.${who}_forever`);
}

/** "PC paused until 15:30 · phone recording" */
export function pauseLine(c: CollectorState): string {
  return `${side("pc", c.paused, c.paused_until)} · ${side("phone", c.phone_paused, c.phone_paused_until)}`;
}
