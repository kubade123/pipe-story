// 0.11 Stats page: the answer of `pipestory stats show` and `pipestory stats app` (pipeline/pipestory/stats.py).
export type Period = "day" | "week" | "month";
export type Device = "pc" | "phone" | "both";

export interface StatsApp {
  name: string; keys: string[]; sec: number; pct: number; device: Device; pc_sec: number; phone_sec: number; sessions: number; category: string;
}
export interface StatsSite { domain: string; sec: number; visits: number; category: string; pct: number }
export interface StatsBar { hour?: number; date?: string; pc_sec: number; phone_sec: number; top_app: string | null }
export interface StatsChapter { key: "morning" | "afternoon" | "night"; from: string; to: string; sec: number; pc_sec: number; phone_sec: number; top_apps: string[] }

export interface StatsPage {
  period: { kind: Period; date: string; from: string; to: string; days: number; days_with_data: number; today: string; prev: string | null; next: string | null };
  headline: {
    screen_sec: number; pc_sec: number; phone_sec: number; sessions: number; devices: { pc: number; phone: number };
    avg_day_sec: number; sessions_day: number; screen_delta_pct: number | null; sessions_delta_pct: number | null;
    first_local: string | null; last_local: string | null;
  };
  baseline: { days: number; screen_sec: number | null; sessions: number | null; needs: number; window_days?: number };
  summary: {
    screen_sec: number; pc_sec: number; phone_sec: number; sessions: number; apps: StatsApp[]; sites: StatsSite[];
    categories: { key: string; sec: number; pct: number }[];
    focus_sec: number; focus_blocks: number; longest_focus_sec: number; scroll_sec: number; focus_pct: number; scroll_pct: number;
  };
  bars: StatsBar[];
  bars_kind: "hour" | "day";
  peak: { index: number; hour: number; sec: number; top_app: string } | null;
  chapters: StatsChapter[];
  unusual: { name: string; sec: number; usual_sec: number } | null;
  streak: number;
  episode: { date: string; title: string | null; episode_no: number | null; opening: string | null } | null;
  live_days: string[];
  busy: boolean;
  language: string;
  voice: string;
  register: string | null;
  story: { paragraph: string[]; callouts: { at: number; text: string }[]; chapters: Record<string, string> };
}

export interface AppHistory {
  name: string; from: string; to: string; weeks: { from: string; to: string; sec: number }[];
  total_sec: number; days_used: number; avg_day_sec: number; device: Device | null; sessions: number;
  hours: number[]; usual_hour: number | null; line: string | null; busy: boolean;
}

/** 0.13 Where the page gets its answers from when it is not the PC's own pipeline (the phone's cache). */
type Answer<T> = T | { ok: false; message: string };
export interface StatsSource {
  show: (period: Period, date: string) => Promise<Answer<StatsPage>>;
  /** absent: no per-app history (it needs the PC's database); the rows are not tappable */
  app?: (name: string, date: string) => Promise<Answer<AppHistory>>;
}
