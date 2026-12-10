// 0.9 phone updates (Updater.kt, docs/RELEASING.md): the GitHub release feed, the APK
// checked (SHA-256, package, version, signing certificate) before Android's installer
// sees it. In a plain browser a stand-in answers; `?update=<state>` shows one state:
// available, downloading, verifying, permission, confirm, error-hash, error-signer,
// uptodate, off.
import { inApp, phoneCall } from "./phone";

export interface PhoneUpdateInfo {
  version: string;
  version_code: number;
  notes: Record<string, string>;
  date?: string | null;
  url?: string | null;
}

export interface PhoneUpdateState {
  auto: boolean;
  channel: "preview" | "stable";
  current: string;
  current_code: number;
  last_check_utc: string | null;
  last_error: string | null;
  available: PhoneUpdateInfo | null;
  snoozed: boolean;
  stage: "idle" | "downloading" | "verifying" | "verified" | "needs_permission" | "installing" | "error";
  received: number;
  total: number;
  error: string | null;
  can_install: boolean;
  install_status: "confirm" | "done" | "failed" | null;
}

const demo = typeof location !== "undefined" ? new URLSearchParams(location.search).get("update") ?? "" : "";
const INFO: PhoneUpdateInfo = {
  version: "0.9.1",
  version_code: 901,
  date: "2026-12-02T09:00:00Z",
  notes: {
    en: "- **Updates arrive in the app**: tap *Download & install*.\n- Faster sync after the PC wakes up.",
    id: "- **Pembaruan datang lewat aplikasi**: ketuk *Unduh & pasang*.\n- Sinkron lebih cepat setelah PC bangun.",
  },
};
const stageOf: Record<string, PhoneUpdateState["stage"]> = {
  downloading: "downloading", verifying: "verifying", permission: "needs_permission", confirm: "installing",
  "error-hash": "error", "error-signer": "error",
};
const mock: PhoneUpdateState = {
  auto: demo !== "off",
  channel: "preview",
  current: "0.9.0",
  current_code: 900,
  last_check_utc: demo && demo !== "off" ? "2026-12-02T09:15:00Z" : null,
  last_error: null,
  available: demo && !["uptodate", "off"].includes(demo) ? INFO : null,
  snoozed: false,
  stage: stageOf[demo] ?? "idle",
  received: 11_800_000,
  total: 29_400_000,
  error: demo.startsWith("error-") ? `i18n:phone.updates.err.${demo.slice(6)}` : null,
  can_install: demo !== "permission",
  install_status: demo === "confirm" ? "confirm" : null,
};

async function call<T>(name: string, args: Record<string, unknown> = {}): Promise<T> {
  if (inApp()) return phoneCall<T>(name, args);
  switch (name) {
    case "updateSet":
      if (typeof args.auto === "boolean") mock.auto = args.auto;
      if (args.channel) mock.channel = args.channel as PhoneUpdateState["channel"];
      break;
    case "updateCheck":
      if (args.manual) mock.last_check_utc = new Date().toISOString();
      break;
    case "updateLater":
      mock.snoozed = true;
      break;
    case "updateDownload":
      mock.stage = "downloading";
      break;
  }
  return structuredClone(mock) as T;
}

export const updateState = () => call<PhoneUpdateState>("updateState");
export const updateCheck = (manual: boolean) => call<PhoneUpdateState>("updateCheck", { manual });
export const updateSet = (change: { auto?: boolean; channel?: string }) => call<PhoneUpdateState>("updateSet", change);
export const updateDownload = () => call<PhoneUpdateState>("updateDownload");
export const updateInstall = () => call<PhoneUpdateState>("updateInstall");
export const updateOpenUnknownSources = () => call<{ opened: boolean }>("updateOpenUnknownSources");
export const updateLater = (code: number) => call<PhoneUpdateState>("updateLater", { version_code: code });

export const busy = (s: PhoneUpdateState | null) => !!s && ["downloading", "verifying", "verified", "installing"].includes(s.stage);
export const pct = (s: PhoneUpdateState) => (s.total > 0 ? Math.min(100, Math.round((s.received / s.total) * 100)) : 0);
