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
  google: { account: null, configured: true, client_source: "built_in", own_client_id: null },
};

const copy = () => structuredClone(fake);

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
