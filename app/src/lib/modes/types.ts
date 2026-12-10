// M7 episode modes: the page documents the pipeline writes to
// episodes/modes/YYYY-MM-DD.<mode>.json (pipeline/pipestory/modes/).

export type ModeId = "story" | "data" | "portfolio" | "learner" | "balance";
export const PAGE_MODES = ["data", "portfolio", "learner", "balance"] as const;
export type PageMode = (typeof PAGE_MODES)[number];

export interface ModeBase {
  schema: "pipestory.mode/1";
  story_date: string;
  mode: PageMode;
  episode_no: number | null;
  title: string | null;
  date_label: string;
  voice: string;
  language: string;
  softened?: boolean;
  validation_status: "passed" | "retried" | "template";
  fallback_reason: string | null;
  model: string | null;
  prompt_version: string;
  generated_at: string;
  notes_used: number;
  secrets_sent: number;
  stale?: boolean;
  action?: "generated" | "unchanged" | "cached";
}

export interface Anomaly { rule: "A" | "B" | "C"; direction: "high" | "low" | "first"; vs: "7d" | "30d" }
export interface Metric {
  key: string; label: string; kind: "dur" | "count" | "clock"; device: "pc" | "phone";
  today: string | null; today_value: number | null; avg_7d: string | null; avg_30d: string | null;
  days_7d: number; days_30d: number; anomaly: Anomaly | null;
  change_7d_pct?: number | null; change_30d_pct?: number | null; change_7d_min?: number | null;
}
export interface DataPage extends ModeBase {
  mode: "data";
  commentary: string;
  metrics: Metric[];
  anomalies: string[];
  baseline_days: { "7d": number; "30d": number };
  charts: {
    hourly: { hour: number; pc_min: number; phone_min: number }[];
    trend: { date: string; screen_min: number | null; phone_min: number | null }[];
    apps: { name: string; minutes: number; device: string }[];
    phone_apps: { name: string; minutes: number; device: string }[];
  };
  empty: boolean;
}

export interface PortfolioEntry {
  candidate_id: string;
  kind: "project" | "new_file" | "shipped" | "note";
  title: string; summary: string; skills: string[];
  project?: string | null; file?: string; files?: string[]; text?: string;
  time?: string; from?: string; to?: string; at?: string; signals?: string[]; source: "screen" | "note";
  status: "pending" | "confirmed" | "rejected";
  confirmed?: { title: string; summary: string; skills: string[]; edited: boolean; decided_at: string };
}
export interface PortfolioPage extends ModeBase {
  mode: "portfolio";
  entries: PortfolioEntry[];
  counts: { pending: number; confirmed: number; rejected: number };
  context: { phone_work_time?: string };
  periods: { week: string; month: string };
}
export interface Rollup {
  kind: "week" | "month"; key: string; label: string; from: string; to: string; count: number;
  bullets: string[]; linkedin: string; writer: string; validation_status: string;
  entries: { date: string; title: string; summary: string; skills: string[] }[];
}

export interface Topic {
  topic_id: string; topic: string; kind: "web" | "file_type" | "note" | "phone"; source: string;
  active_sec: number; visits: number; first: string; skills: string[]; til?: string; question?: string; answer?: string;
}
export interface ReviewCard { card_id: string; from_date: string; topic: string; question: string; answer?: string; label?: string | null; box: number; result?: string; due?: string; retired?: boolean }
export interface LearnerPage extends ModeBase {
  mode: "learner";
  topics: Topic[];
  learning: { learning_sec: number; doing_sec: number; learning_pct: number; learning: string; doing: string };
  streak: { days: number; longest: number; learning_days_30: number };
  skills: { skill: string; learning_min: number; doing_min: number; days: number; today: boolean }[];
  sources: string[];
  review?: { due: ReviewCard[]; answered: ReviewCard[]; tomorrow: { card_id: string; topic: string; question: string }[] };
}

export interface BalancePage extends ModeBase {
  mode: "balance";
  screen: string; first_activity: string | null; last_activity: string | null;
  breaks: number; break_list: { start: string; end: string; duration: string }[]; longest_break: string;
  stretch: string; stretch_from: string | null; stretch_to: string | null; stretches_over_90: number;
  after_23: string; late_nights_7d: number; focus: string; focus_pct: number; app_switches: number;
  fragmented_hours: number; fragmented_at: string[];
  phone: string | null; pickups: number | null; phone_after_23: string | null;
  strip: [number, number, string | null, string][]; phone_strip: [number, number, string | null, string][];
  rules: string[]; reflection: string; suggestions: { rule_id: string; text: string }[];
}

export type ModePage = DataPage | PortfolioPage | LearnerPage | BalancePage;
