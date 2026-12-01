// One state for the update banner (App.svelte) and Settings › App › Updates.
import { msg, tmsg, type Msg } from "./i18n.svelte";
import {
  demoError,
  demoProgress,
  onUpdateEvent,
  updateCheck,
  updateInstall,
  updateLater,
  updateSet,
  updateStatus,
  type UpdateInfo,
  type UpdateProgress,
  type UpdateStatus,
} from "./updates";

export const upd = $state({
  status: null as UpdateStatus | null,
  progress: demoProgress() as UpdateProgress | null,
  /** an install that failed (a message, shown with tm()) */
  error: (demoError() ? msg(demoError()) : "") as Msg | string,
  checking: false,
  /** "Later" pressed in this session */
  hidden: false,
  /** "What's new" open in the banner */
  notesOpen: false,
});

/** The banner shows when a newer version is known and not put off. */
export function bannerVisible(s: UpdateStatus | null = upd.status): s is UpdateStatus & { available: UpdateInfo } {
  return !!s?.available && !s.snoozed && !upd.hidden;
}

export async function refreshUpdate(): Promise<void> {
  upd.status = await updateStatus().catch(() => upd.status);
}

export async function checkNow(): Promise<void> {
  upd.checking = true;
  upd.error = "";
  try {
    upd.status = await updateCheck();
    upd.hidden = false;
  } catch (e) {
    upd.error = tmsg(e);
  } finally {
    upd.checking = false;
  }
}

export async function setUpdates(change: { auto?: boolean; channel?: string }): Promise<void> {
  upd.status = await updateSet(change);
}

/** Install & restart; `page` is reopened after the restart. Only returns on failure. */
export async function installNow(page: string): Promise<void> {
  upd.error = "";
  upd.progress = { stage: "checking" };
  try {
    await updateInstall(page);
  } catch (e) {
    upd.error = tmsg(e);
    upd.progress = null;
    await refreshUpdate();
  }
}

export async function later(): Promise<void> {
  upd.hidden = true;
  upd.notesOpen = false;
  const v = upd.status?.available?.version;
  if (v) upd.status = await updateLater(v).catch(() => upd.status);
}

/** Listen to the Rust side (new version found, install progress). */
export function watchUpdates(): () => void {
  const off = [
    onUpdateEvent<UpdateInfo>("update-available", () => {
      upd.hidden = false;
      refreshUpdate();
    }),
    onUpdateEvent<UpdateProgress>("update-progress", (p) => (upd.progress = p)),
  ];
  refreshUpdate();
  return () => off.forEach((u) => u.then((f) => f()));
}
