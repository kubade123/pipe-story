// Settings → Phone companion (docs/ANDROID_COMPANION.md). The Rust side runs the
// LAN sync service in-process; in a plain browser (vite dev, tests) a stand-in answers.
import { inTauri } from "./api";

export interface CompanionDevice {
  device_id: string;
  name: string | null;
  app_version: string | null;
  paired_utc: string | null;
  last_seen_utc: string | null;
  last_upload_utc: string | null;
  events_received: number | null;
  notes_received: number | null;
}

export interface CompanionStatus {
  enabled: boolean;
  running: boolean;
  address: string | null;
  fingerprint: string | null;
  devices: CompanionDevice[];
  error: string | null;
  log: string;
}

export interface PairingOffer {
  payload: string;
  svg: string;
  expires_in_sec: number;
}

async function invoke<T>(cmd: string, args?: Record<string, unknown>): Promise<T> {
  const core = await import("@tauri-apps/api/core");
  return core.invoke<T>(cmd, args);
}

const fake: CompanionStatus = {
  enabled: false,
  running: false,
  address: null,
  fingerprint: null,
  devices: [],
  error: null,
  log: "C:\\Users\\you\\AppData\\Local\\PipeStory\\logs\\sync.log",
};

export async function companionStatus(): Promise<CompanionStatus> {
  return inTauri() ? invoke<CompanionStatus>("companion_status") : structuredClone(fake);
}

export async function companionEnable(on: boolean): Promise<CompanionStatus> {
  if (inTauri()) return invoke<CompanionStatus>("companion_enable", { on });
  fake.enabled = fake.running = on;
  fake.address = on ? "192.168.1.20:47823" : null;
  fake.fingerprint = on ? "3F".repeat(32) : null;
  return structuredClone(fake);
}

export async function companionPair(): Promise<PairingOffer> {
  if (inTauri()) return invoke<PairingOffer>("companion_pair");
  const payload = `pipestory-pair:v1?h=192.168.1.20&p=47823&s=${"0".repeat(32)}&f=${"3F".repeat(32)}&n=My%20PC&i=pc-demo`;
  return { payload, svg: "", expires_in_sec: 600 };
}

export async function companionUnpair(deviceId: string): Promise<CompanionStatus> {
  if (inTauri()) return invoke<CompanionStatus>("companion_unpair", { deviceId });
  fake.devices = fake.devices.filter((d) => d.device_id !== deviceId);
  return structuredClone(fake);
}
