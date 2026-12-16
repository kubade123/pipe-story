// Settings → Sync & backup (docs/RELAY.md): the encrypted relay in the owner's Google Drive
// (or a folder). The Rust side does the work on its own thread; in a plain browser (vite dev,
// web e2e) a stand-in answers.
import { inTauri } from "./api";

export interface RelayError {
  /** offline | auth | full | other: the message key under ui.relay.err.* */
  kind: string;
  message: string;
  at_ms?: number;
}

export interface RelayStatus {
  enabled: boolean;
  backend: "gdrive" | "folder";
  folder: string | null;
  key_id: string | null;
  last_sync_ms: number | null;
  last_backup_ms: number | null;
  last_backup: { date: string; files: number; bytes: number; snapshots: number } | null;
  last_error: RelayError | null;
  counts: { bad_blobs?: number; conflicts?: number } | null;
  busy: boolean;
  /** a restore is running (docs/RELAY.md §7.1) */
  restoring?: boolean;
  /** retired library keys kept after removing a device (§2.4) */
  old_keys?: number;
  /** when the recovery phrase was made; null: none yet (§2.3) */
  phrase_made_ms?: number | null;
  /** the one-time "make your recovery phrase" prompt was shown */
  phrase_prompted?: boolean;
  /** since when another PC is the main one; this PC does nothing (§1.1) */
  not_main_ms?: number | null;
  /** retired keys being closed; `waiting`: items kept for a retry that hold it open (§2.4) */
  closing?: { key_id: string; waiting: number; since_ms: number }[];
  /** a retired key closed after 7 days with items still failing: what was dropped */
  close_warning?: { key_id: string; dropped: number; devices: string[]; at_ms: number } | null;
  /** a claim that does not open with the phrase key was ignored (§1.1) */
  junk_claim_ms?: number | null;
  /** this PC has the recovery phrase's key (needed to take over) */
  has_phrase?: boolean;
  /** a phone was removed; the key changes once this PC is the main one (§2.4) */
  rotate_pending?: boolean;
  /** a restore stopped while moving files: Finish or Undo (§7.1) */
  restore_unfinished?: boolean;
  /** a retired key this PC cannot open is kept as it is (§2.4) */
  keyring_problem?: boolean;
  google: {
    account: { email: string | null; scopes: string[]; connected_ms: number } | null;
    /** a client is available (built in, or the owner's own) */
    configured: boolean;
    client_source: "own" | "built_in" | null;
    own_client_id: string | null;
  };
}

/** One relay cycle, as the `relay-cycle` event tells it. */
export interface RelayCycle {
  ok: boolean;
  error?: RelayError;
  conflicts?: { device: string; op: string; target: string; reason?: string | null }[];
  backup?: number | null;
}

async function invoke<T>(cmd: string, args?: Record<string, unknown>): Promise<T> {
  const core = await import("@tauri-apps/api/core");
  return core.invoke<T>(cmd, args);
}

const fake: RelayStatus = {
  enabled: false,
  backend: "gdrive",
  folder: null,
  key_id: null,
  last_sync_ms: null,
  last_backup_ms: null,
  last_backup: null,
  last_error: null,
  counts: null,
  busy: false,
  restoring: false,
  old_keys: 0,
  phrase_made_ms: null,
  phrase_prompted: false,
  not_main_ms: null,
  restore_unfinished: false,
  keyring_problem: false,
  closing: [],
  close_warning: null,
  junk_claim_ms: null,
  has_phrase: true,
  google: { account: null, configured: true, client_source: "built_in", own_client_id: null },
};

const copy = () => structuredClone(fake);

/** The browser stand-in's status, for tests and screenshots. */
export const fakeRelay = fake;

export async function relayStatus(): Promise<RelayStatus> {
  return inTauri() ? invoke<RelayStatus>("relay_status") : copy();
}

export async function relaySet(change: { enabled?: boolean; backend?: "gdrive" | "folder"; folder?: string }): Promise<RelayStatus> {
  if (inTauri()) return invoke<RelayStatus>("relay_set", change);
  if (change.backend) fake.backend = change.backend;
  if (change.folder !== undefined) fake.folder = change.folder;
  if (change.enabled !== undefined) {
    fake.enabled = change.enabled;
    if (change.enabled) {
      fake.key_id = "9f1c2b7a4e5d6c3b";
      fake.last_sync_ms = Date.now();
      fake.last_backup_ms = Date.now();
      fake.last_backup = { date: new Date().toISOString().slice(0, 10), files: 1842, bytes: 734_003_200, snapshots: 1 };
    }
  }
  return copy();
}

export async function relaySyncNow(): Promise<RelayStatus> {
  if (inTauri()) return invoke<RelayStatus>("relay_sync_now");
  fake.last_sync_ms = Date.now();
  return copy();
}

export async function relayBackupNow(): Promise<RelayStatus> {
  if (inTauri()) return invoke<RelayStatus>("relay_backup_now");
  fake.last_backup_ms = Date.now();
  return copy();
}

/** Opens the browser for Google sign-in and waits (up to 5 minutes) for it. */
export async function googleConnect(): Promise<RelayStatus> {
  if (inTauri()) return invoke<RelayStatus>("google_connect");
  fake.google.account = { email: "you@gmail.com", scopes: ["openid", "email", "https://www.googleapis.com/auth/drive.appdata"], connected_ms: Date.now() };
  return copy();
}

export async function googleDisconnect(): Promise<RelayStatus> {
  if (inTauri()) return invoke<RelayStatus>("google_disconnect");
  fake.google.account = null;
  if (fake.backend === "gdrive") fake.enabled = false;
  return copy();
}

export async function googleSetClient(id: string, secret: string): Promise<RelayStatus> {
  if (inTauri()) return invoke<RelayStatus>("google_set_client", { id, secret });
  fake.google.own_client_id = id.trim() || null;
  fake.google.client_source = id.trim() ? "own" : "built_in";
  return copy();
}

/** After each relay cycle (conflicts go to the Jobs page). */
export async function onRelayCycle(fn: (c: RelayCycle) => void): Promise<() => void> {
  if (!inTauri()) return () => {};
  const { listen } = await import("@tauri-apps/api/event");
  return listen<RelayCycle>("relay-cycle", (e) => fn(e.payload));
}

// ------------------------------------------------------ recovery phrase --

/** A new phrase: 24 words shown once, and the 3 positions (1-based) to type back. */
export interface NewPhrase {
  words: string[];
  ask: number[];
}

// the browser stand-in's phrase (BIP39 words; never a real one)
const FAKE_WORDS = "letter advice cage absurd amount doctor acoustic avoid letter advice cage absurd amount doctor acoustic avoid letter advice cage absurd amount doctor acoustic bless".split(" ");

export async function relayPhraseNew(): Promise<NewPhrase> {
  if (inTauri()) return invoke<NewPhrase>("relay_phrase_new");
  return { words: [...FAKE_WORDS], ask: [3, 11, 20] };
}

/** The 3 typed words; wrong ones throw i18n:ui.recovery.err.confirm. */
export async function relayPhraseConfirm(answers: string[]): Promise<RelayStatus> {
  if (inTauri()) return invoke<RelayStatus>("relay_phrase_confirm", { answers });
  const ok = [3, 11, 20].every((p, i) => (answers[i] ?? "").trim().toLowerCase() === FAKE_WORDS[p - 1]);
  if (!ok) throw new Error("i18n:ui.recovery.err.confirm");
  fake.phrase_made_ms = Date.now();
  fake.phrase_prompted = true;
  return copy();
}

export async function relayPhraseCancel(): Promise<void> {
  if (inTauri()) await invoke("relay_phrase_cancel");
}

export async function relayPhrasePrompted(): Promise<RelayStatus> {
  if (inTauri()) return invoke<RelayStatus>("relay_phrase_prompted");
  fake.phrase_prompted = true;
  return copy();
}

// -------------------------------------------------------------- restore --

export interface RestorePeek {
  /** a recovery phrase was made for this backup */
  keywrap: boolean;
  snapshots: number;
  newest_ms: number | null;
  /** files already in this PC's data folder (a restore would replace them) */
  data_files: number;
}

export interface Snapshot {
  path: string;
  date: string;
  created_ms: number;
  files: number;
  bytes: number;
}

export interface RestoreProgress {
  files_done: number;
  files_total: number;
  bytes_done: number;
  bytes_total: number;
}

/** A `relay-restore` event. */
export interface RestoreEvent {
  progress?: RestoreProgress;
  done?: number;
  error?: string;
}

const fakeSnaps: Snapshot[] = [
  { path: "backup/s/aa", date: "2026-12-15", created_ms: Date.UTC(2026, 11, 15, 9, 12), files: 1842, bytes: 734_003_200 },
  { path: "backup/s/bb", date: "2026-12-14", created_ms: Date.UTC(2026, 11, 14, 9, 3), files: 1830, bytes: 731_800_100 },
  { path: "backup/s/cc", date: "2026-12-08", created_ms: Date.UTC(2026, 11, 8, 9, 40), files: 1790, bytes: 720_100_000 },
];
let fakeListeners: ((e: RestoreEvent) => void)[] = [];
let fakeTimer: ReturnType<typeof setInterval> | undefined;
let fakeProgress: RestoreProgress = { files_done: 0, files_total: 0, bytes_done: 0, bytes_total: 0 };
const fakeEmit = (e: RestoreEvent) => fakeListeners.forEach((f) => f(e));
/** The browser stand-in's data folder has data (tests and screenshots set it). */
export const fakeRestore = { dataFiles: 0, stepMs: 120 };

export async function restorePeek(backend?: "gdrive" | "folder", folder?: string): Promise<RestorePeek> {
  if (inTauri()) return invoke<RestorePeek>("restore_peek", { backend, folder });
  return { keywrap: true, snapshots: fakeSnaps.length, newest_ms: fakeSnaps[0].created_ms, data_files: fakeRestore.dataFiles };
}

/** The typed phrase opens the backup's keys; wrong words throw an i18n:ui.recovery.err.* message. */
/** Backups the phrase's keys do not open (§7.1); `newer`: one is newer than every one they do. */
export interface Unreadable {
  count: number;
  newer: boolean;
  newest_ms: number | null;
}

export const fakeUnreadable: Unreadable = { count: 0, newer: false, newest_ms: null };

export async function restoreUnlock(words: string): Promise<{ snapshots: Snapshot[]; unreadable?: Unreadable }> {
  if (inTauri()) return invoke<{ snapshots: Snapshot[]; unreadable?: Unreadable }>("restore_unlock", { words });
  const n = words.trim().split(/\s+/).filter(Boolean);
  if (n.length !== 24) throw new Error(`i18n:ui.recovery.err.count|{"count":${n.length}}`);
  if (n.join(" ").toLowerCase() !== FAKE_WORDS.join(" ")) throw new Error("i18n:ui.recovery.err.wrong");
  return { snapshots: structuredClone(fakeSnaps), unreadable: { ...fakeUnreadable } };
}

export async function restoreStart(snapshot: string, overwrite: boolean): Promise<void> {
  if (inTauri()) return invoke("restore_start", { snapshot, overwrite });
  if (fakeRestore.dataFiles > 0 && !overwrite) throw new Error("i18n:ui.restore.err.not_empty");
  const s = fakeSnaps.find((x) => x.path === snapshot) ?? fakeSnaps[0];
  // resume: what was done stays done
  if (fakeProgress.files_total !== s.files) fakeProgress = { files_done: 0, files_total: s.files, bytes_done: 0, bytes_total: s.bytes };
  clearInterval(fakeTimer);
  fakeTimer = setInterval(() => {
    const p = fakeProgress;
    p.files_done = Math.min(p.files_total, p.files_done + Math.ceil(p.files_total / 8));
    p.bytes_done = Math.round((p.bytes_total * p.files_done) / p.files_total);
    fakeEmit({ progress: { ...p } });
    if (p.files_done >= p.files_total) {
      clearInterval(fakeTimer);
      fakeEmit({ done: p.files_total });
      fakeProgress = { files_done: 0, files_total: 0, bytes_done: 0, bytes_total: 0 };
    }
  }, fakeRestore.stepMs);
}

export async function restoreCancel(): Promise<void> {
  if (inTauri()) return invoke("restore_cancel");
  clearInterval(fakeTimer);
  fakeEmit({ error: "i18n:ui.restore.err.cancelled" });
}

/** "Make this PC the main again" (§1.1). */
export async function relayTakeOver(): Promise<RelayStatus> {
  if (inTauri()) {
    await invoke("relay_take_over");
    return invoke<RelayStatus>("relay_status");
  }
  if (!fake.has_phrase) throw new Error("i18n:ui.relay.err.take_over_phrase");
  fake.not_main_ms = null;
  return copy();
}

/** A restore stopped while moving files: finish it (§7.1); the app restarts after. */
export async function restoreResume(): Promise<number> {
  if (inTauri()) return invoke<number>("restore_resume");
  fake.restore_unfinished = false;
  fake.enabled = true;
  return 1842;
}

/** A restore stopped while moving files: undo it (§7.1); the app restarts after. */
export async function restoreRollback(): Promise<void> {
  if (inTauri()) return invoke("restore_rollback");
  fake.restore_unfinished = false;
}

export async function restoreRestart(): Promise<void> {
  if (inTauri()) return invoke("restore_restart");
  location.reload();
}

export async function onRestore(fn: (e: RestoreEvent) => void): Promise<() => void> {
  if (!inTauri()) {
    fakeListeners.push(fn);
    return () => (fakeListeners = fakeListeners.filter((f) => f !== fn));
  }
  const { listen } = await import("@tauri-apps/api/event");
  return listen<RestoreEvent>("relay-restore", (e) => fn(e.payload));
}
