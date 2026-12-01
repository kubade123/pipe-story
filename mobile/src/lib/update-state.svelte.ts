// One update state for the phone's banner and its Settings card (polled while busy).
import { i18n } from "$shared/i18n.svelte";
import { noteLines } from "$shared/updates";
import { busy, updateCheck, updateDownload, updateInstall, updateLater, updateOpenUnknownSources, updateSet, updateState, type PhoneUpdateState } from "./updates";
import { errText } from "./phone";

export const pu = $state({ s: null as PhoneUpdateState | null, checking: false, notes: false, hidden: false, error: "" });
let timer: ReturnType<typeof setInterval> | undefined;

function poll() {
  clearInterval(timer);
  timer = setInterval(async () => {
    pu.s = await updateState().catch(() => pu.s);
    if (!busy(pu.s) || pu.s?.stage === "installing") clearInterval(timer);
  }, 500);
}

export async function refreshPhoneUpdate(onOpen = false): Promise<void> {
  try {
    // when the app opens: a check if one is due (at most every 6 h, and only when on)
    pu.s = onOpen ? await updateCheck(false) : await updateState();
  } catch (e) {
    pu.error = errText(e);
  }
  if (busy(pu.s)) poll();
}

export async function checkPhoneNow(): Promise<void> {
  pu.checking = true;
  pu.error = "";
  try {
    pu.s = await updateCheck(true);
    pu.hidden = false;
  } catch (e) {
    pu.error = errText(e);
  } finally {
    pu.checking = false;
  }
}

export async function setPhoneUpdates(change: { auto?: boolean; channel?: string }): Promise<void> {
  pu.s = await updateSet(change).catch((e) => { pu.error = errText(e); return pu.s; });
}

export async function downloadPhoneUpdate(): Promise<void> {
  pu.error = "";
  try {
    pu.s = await updateDownload();
    poll();
  } catch (e) {
    pu.error = errText(e);
  }
}

/** After "Install unknown apps" was allowed. */
export async function installPhoneUpdate(): Promise<void> {
  pu.error = "";
  try {
    pu.s = await updateInstall();
  } catch (e) {
    pu.error = errText(e);
  }
}

export const openUnknownSources = () => updateOpenUnknownSources().catch(() => null);

export async function laterPhone(): Promise<void> {
  pu.hidden = true;
  if (pu.s?.available) pu.s = await updateLater(pu.s.available.version_code).catch(() => pu.s);
}

export function phoneNotes(s: PhoneUpdateState | null): string[] {
  const n = s?.available?.notes ?? {};
  return noteLines(n[i18n.lang] ?? n.en ?? Object.values(n)[0] ?? "");
}
