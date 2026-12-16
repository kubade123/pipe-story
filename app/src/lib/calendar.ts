// Settings → Capture → Calendar (docs/CALENDAR.md): the Rust side signs in and fetches;
// in a plain browser (vite dev, web e2e) a stand-in answers.
import { inTauri } from "./api";

export interface CalendarStatus {
  connected: boolean;
  email: string | null;
  calendar_list: { id: string; name: string; primary: boolean }[];
  last_sync_ms: number | null;
  error: string | null;
}

async function invoke(cmd: string): Promise<CalendarStatus> {
  const core = await import("@tauri-apps/api/core");
  return core.invoke<CalendarStatus>(cmd);
}

let fake: CalendarStatus = { connected: false, email: null, calendar_list: [], last_sync_ms: null, error: null };

export async function calendarStatus(): Promise<CalendarStatus> {
  return inTauri() ? invoke("calendar_status") : structuredClone(fake);
}

/** Opens the browser to add the read-only calendar permission to the Google sign-in. */
export async function calendarConnect(): Promise<CalendarStatus> {
  if (inTauri()) return invoke("calendar_connect");
  fake = {
    connected: true,
    email: "you@gmail.com",
    calendar_list: [{ id: "you@gmail.com", name: "you@gmail.com", primary: true }, { id: "team", name: "Data team", primary: false }],
    last_sync_ms: Date.now(),
    error: null,
  };
  return structuredClone(fake);
}

export async function calendarSync(): Promise<CalendarStatus> {
  if (inTauri()) return invoke("calendar_sync");
  fake.last_sync_ms = Date.now();
  return structuredClone(fake);
}

export async function calendarDisconnect(): Promise<CalendarStatus> {
  if (inTauri()) return invoke("calendar_disconnect");
  fake = { connected: false, email: null, calendar_list: [], last_sync_ms: null, error: null };
  return structuredClone(fake);
}
