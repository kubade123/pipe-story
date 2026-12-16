// JSON shapes of `pipestory config show|save`, `llm-check --json`, `health --json`.

export type Provider = "ollama" | "openai_compatible" | "anthropic" | "none";

/** One provider's own settings ([llm.<provider>] in pipestory.toml, 0.10.1). */
export interface ProviderTable {
  base_url?: string;
  model?: string;
  api_key_env?: string;
  effort?: "low" | "medium" | "high" | "xhigh" | "max" | "" | string;
  [k: string]: unknown;
}

/** [llm]: the choice and what all providers share; each provider's settings in its table.
 *  (Files from 0.10.0 had base_url/model/... flat here: settings/llm.ts normalizeLlm.) */
export interface LlmValues {
  provider: Provider;
  allow_cloud?: boolean;
  ollama?: ProviderTable;
  openai_compatible?: ProviderTable;
  anthropic?: ProviderTable;
  /** old flat keys, only until normalizeLlm moved them */
  base_url?: string;
  model?: string;
  api_key_env?: string;
  effort?: string;
  [k: string]: unknown;
}

export interface MusicValues {
  pc: boolean;
  phone: boolean;
  counts: "music" | "everything";
  show: "story" | "list" | "off";
  always_channels: string[];
  never_channels: string[];
}

export const MUSIC_DEFAULTS: MusicValues = { pc: true, phone: false, counts: "music", show: "story", always_channels: [], never_channels: [] };

export interface SettingsValues {
  timezone: string;
  day_start: string;
  passive_apps: string[];
  passive_title_patterns: string[];
  denylist_apps: string[];
  denylist_domains: string[];
  denylist_title_patterns: string[];
  work_allowlist_domains: string[];
  internal_hostnames: string[];
  stories_dir: string;
  /** days to keep raw activity data */
  retention_bronze_days?: number;
  profile: { name: string; role: string; city: string; weekly_goal: string; inside_jokes: string[]; avoid_topics: string[] };
  llm: LlmValues;
  narrator: { default_voice: string; id_register?: "auto" | "aku-kamu" | "gue-lo" };
  notify?: { toast?: boolean };
  app?: { autostart?: boolean; morning_time?: string; nudge?: boolean; nudge_time?: string; autostart_asked?: boolean };
  screenshots?: {
    enabled?: boolean;
    max_per_day?: number;
    polaroid_filter?: boolean;
    exclude_apps: string[];
    exclude_title_patterns: string[];
    ocr_to_storyteller?: "local_only" | "allowed" | "never";
    /** days to keep candidates the episode did not use; 0 = delete when the episode is built */
    keep_unchosen_days?: number;
    /** days to keep the ones it used; 0 = forever */
    keep_chosen_days?: number;
  };
  voice?: { enabled?: boolean; whisper_model?: "tiny" | "base" | "small"; keep_audio_days?: number; max_minutes?: number };
  /** app: "auto" (Windows' language) or a code; stories: "same" (as the app) or a code. */
  language?: { app: string; stories: string };
  /** 0.24 the system-wide quick-note shortcut */
  quicknote?: { enabled?: boolean; hotkey?: string };
  modes?: { show_balance?: boolean; learning_domains?: string[] };  // M7
  /** 0.15 music: the episode's soundtrack */
  music?: MusicValues;
  /** sleep and steps from the phone's Health Connect */
  health?: { phone: boolean };
  calendar?: { on: boolean; calendars: string[]; location: boolean };
  /** weekly boss fight */
  boss?: { enabled: boolean };
  /** moments of the day: on/off and the apps never to make a moment from */
  moments?: { enabled: boolean; never_apps: string[] };
  [k: string]: unknown;
}

export interface ConfigShow {
  path: string;
  exists: boolean;
  data_home: string;
  ok: boolean;
  error: string | null;
  warnings: string[];
  values: SettingsValues;
  provider_defaults: Record<string, { base_url: string; model: string; api_key_env?: string }>;
  stories_dir_effective: string;
  api_key_stored: Record<string, boolean>;
  cloud: { is_cloud: boolean; approved: boolean };
  languages?: { code: string; name: string; english_name: string }[];
  system_language?: string;
}

export interface SaveResult {
  ok: boolean;
  errors: Record<string, string>;
  path?: string;
}

export interface LlmCheck {
  ok: boolean;
  code: number;
  message: string;
  is_cloud?: boolean;
}

export interface HealthCheck {
  /** a message key (Rust and Python checks can send one; the UI translates it) */
  key?: string;
  params?: Record<string, unknown>;
  id: string;
  label: string;
  status: "ok" | "warn" | "fail";
  detail: string;
  fix: string;
  /** technical details, shown collapsed (the raw error) */
  more?: string;
  /** the day the "Try again" button builds (the morning build failed) */
  retry?: string;
}

/** I2: the last morning build that did not work (`pipestory build-status`). */
export interface BuildFailure {
  date: string;
  at: string;
  tries: number;
  kind: string;
  template: boolean;
  reason: string;
  why: string;
}

/** I3: a heavy background job (`pipestory heavy`). */
export interface HeavyJob {
  id: string;
  kind: string;
  label: string;
  state: "queued" | "running" | "paused" | "done" | "failed";
  pct: number | null;
  step: string;
  error: string;
}
export type HeavyWhen = "idle_or_ac" | "idle" | "ac" | "always";
export interface HeavyState {
  paused_all: boolean;
  settings: { when: HeavyWhen; idle_minutes: number };
  jobs: HeavyJob[];
  /** why nothing runs right now ("" when the PC is ready) */
  blocked: string;
}

export interface CollectorState {
  running: boolean;
  exe: string;
  log: string;
  wanted?: boolean | null;
  restarts?: number;
  paused?: boolean;
  paused_until?: string | null;
  pause_label?: string | null;
  /** 0.16: the phone's pause as the PC set or heard it (older apps: absent) */
  phone_paused?: boolean;
  phone_paused_until?: string | null;
  phone_paired?: boolean;
}

export interface MorningAnswer {
  action: "not_setup" | "not_due" | "exists" | "no_data" | "built" | "failed" | "build";
  date?: string;
  morning_time?: string;
  due_local?: string;
  next_check_sec: number;
  title?: string;
  episode_no?: number;
  message?: string;
}

export interface CloudPreview {
  provider: string;
  base_url: string;
  is_cloud: boolean;
  approved: boolean;
  date: string | null;
  payload: unknown;
  message: string;
}

export interface JobResult {
  code: number;
  stderr: string;
}
