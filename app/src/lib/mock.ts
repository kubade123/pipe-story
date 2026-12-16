// Browser-only stand-in for the pipeline CLI (vite dev preview, screenshots).
// The real app always uses the bundled pipestory.exe.
import type { BuildFailure, CollectorState, ConfigShow, HeavyState, JobResult, SettingsValues } from "./settings-types";
import { modesMock } from "./modes/mock";
import { statsMock } from "./stats/mock";
import { photoMock, photosMock } from "./photos-mock";
import { todosMock } from "./todos-mock";
import { betsMock, ratingsMock } from "./bets-mock";

const defaults: SettingsValues = {
  timezone: "system",
  day_start: "04:00",
  passive_apps: ["Zoom.exe", "ms-teams.exe"],
  passive_title_patterns: ["YouTube", "Netflix"],
  denylist_apps: [],
  denylist_domains: [],
  denylist_title_patterns: [],
  work_allowlist_domains: ["github.com", "stackoverflow.com", "docs.*"],
  internal_hostnames: [],
  stories_dir: "",
  profile: { name: "", role: "data engineer", city: "", weekly_goal: "", inside_jokes: [], avoid_topics: [] },
  llm: { provider: "ollama", allow_cloud: false, ollama: { base_url: "http://localhost:11434", model: "llama3.1:8b" },
    openai_compatible: { base_url: "http://localhost:20128/v1", model: "", api_key_env: "" }, anthropic: { model: "claude-haiku-5-5", effort: "medium", api_key_env: "", base_url: "" } },
  narrator: { default_voice: "roast" },
  app: { autostart: true, morning_time: "08:30", nudge: true, nudge_time: "21:00" },
  voice: { enabled: true, whisper_model: "small", keep_audio_days: 30, max_minutes: 10 },
  retention_bronze_days: 30,
  screenshots: { enabled: false, max_per_day: 200, polaroid_filter: true, exclude_apps: [], exclude_title_patterns: [], ocr_to_storyteller: "local_only", keep_unchosen_days: 0, keep_chosen_days: 0 },
  modes: { show_balance: true, learning_domains: [] },
  boss: { enabled: true },
  moments: { enabled: true, never_apps: [] },
  music: { pc: true, phone: false, counts: "music", show: "story", always_channels: [], never_channels: [] },
  health: { phone: false },
  calendar: { on: false, calendars: [], location: false },
};
const notes: Record<string, unknown>[] = [];
// I2/I3 browser preview: `?buildfail` shows a failed morning build; the heavy list starts with two demo jobs
const failShown = () => typeof location !== "undefined" && /[?&]buildfail\b/.test(location.search);
const FAILURE = { date: "2026-11-28", at: "2026-11-29T01:41:00Z", tries: 4, kind: "network", template: false, reason: "ollama: http://localhost:11434 did not answer within 60 s\nTraceback (most recent call last):\n  File \"narrator/providers.py\", line 285, in complete\nProviderError: Ollama did not answer within 60 s",
  why: "The storyteller could not be reached (network or service problem)." };
let failureOn = true;
const heavyState: HeavyState = {
  paused_all: false, settings: { when: "idle_or_ac", idle_minutes: 5 }, blocked: "waiting until the PC is idle or plugged in",
  jobs: typeof location !== "undefined" && /[?&]heavy\b/.test(location.search)
    ? [{ id: "a1", kind: "noop", label: "Story reel · 28 Nov", state: "running", pct: 40, step: "2/5", error: "" }, { id: "b2", kind: "noop", label: "Cloud backup", state: "queued", pct: null, step: "", error: "" }]
    : [],
};
const DEMO_RESUME = {
  show: true, today: "2026-11-29", date: "2026-11-28", ended: "23:12",
  items: [
    { kind: "project", name: "pipe-story", app: "VS Code", path: "C:\\dev\\pipe-story" },
    { kind: "file", name: "partition.py", app: "VS Code", path: "C:\\dev\\pipe-story\\partition.py" },
    { kind: "file", name: "quarterly-plan.docx", app: "Word" },
  ],
  sites: [
    { domain: "duckdb.org", title: "Window functions – DuckDB", url: "https://duckdb.org/docs/sql/window_functions" },
    { domain: "github.com", title: "Partition pruning by story day", url: "https://github.com/acme/pipe-story/pull/42" },
    { domain: "stackoverflow.com", title: "Why is my query scanning every partition?", url: "https://stackoverflow.com/questions/list" },
  ],
  apps: [{ key: "Code.exe", name: "VS Code" }, { key: "chrome.exe", name: "Chrome" }, { key: "WindowsTerminal.exe", name: "Windows Terminal" }],
  next_time: "The partition fix returns",
};
const DEMO_TITLES: Record<string, string> = { "2026-11-28": "The Tab That Ate the Morning", "2026-11-25": "Hello, main.rs", "2026-11-29": "The Model That Finally Trained" };
const stars = new Set<string>();
// demo moments for the library (a year of days, a few pictures drawn by photos-mock)
const DEMO_MOMENTS = (() => {
  const kinds = ["best", "funny", "comeback", "late_night", "gaming", "learned"] as const;
  const titles: Record<string, string[]> = {
    best: ["Shipped before lunch", "The build went green"], funny: ["Twenty tabs, zero progress", "YouTube again, on the same file"], comeback: ["Back from the long break"],
    late_night: ["Still here at midnight"], gaming: ["Just one more round"], learned: ["What a left join does"],
  };
  const pics = ["lunch", "chart", "game1", "game2"];
  const out: Record<string, unknown>[] = [];
  const n = new Date();
  const lastYear = `${n.getFullYear() - 1}-${String(n.getMonth() + 1).padStart(2, "0")}-${String(n.getDate()).padStart(2, "0")}`;  // so "on this day" shows
  const days = ["2026-11-29", "2026-11-28", "2026-11-25", "2026-11-12", "2026-10-30", "2026-10-02", "2026-09-17", "2026-08-05", "2026-06-21", "2026-03-09", lastYear, lastYear];
  days.forEach((d, i) => {
    const k = kinds[i % kinds.length];
    const hm = `${String(9 + (i % 12)).padStart(2, "0")}:${i % 2 ? "15" : "40"}`;
    const ttl = titles[k][i % titles[k].length];
    out.push({
      moment_id: `${d}-${k}-${hm.replace(":", "")}`, story_date: d, kind: k, start: hm, end: hm, title: ttl,
      caption: `${ttl}. A short caption from the storyteller about that moment.`, score: 70, state: i === 2 ? "starred" : "auto",
      media: [{ type: "photo", photo: { beat_id: `b${i}`, kind: "mine", source: "mine", time: hm, big: "", lines: [], caption: "", image: `sim:${pics[i % pics.length]}`, photo_id: `p${i}` } },
        ...(k === "funny" ? [{ type: "voice", note_id: "n", from_sec: 0, to_sec: 6, quote: "anjir, kok bisa gini wkwk" }] : [])],
    });
  });
  return out;
})();

export const DEMO_VOICE =
  "The loss curve finally bent today, after three days of nothing. Honestly I almost gave up on the whole run. Also, the forty minutes of YouTube was lunch, okay? Tomorrow I will write the runbook and clean up the notebooks.";
/** Demo transcript: words at a steady pace, a pause (and so a paragraph) after each sentence. */
export function demoTranscript(id: string) {
  const words: { w: string; start: number; end: number }[] = [];
  const paragraphs: { start: number; end: number; first: number; last: number }[] = [];
  let t = 0;
  let first = 0;
  for (const w of DEMO_VOICE.split(" ")) {
    words.push({ w, start: Math.round(t * 100) / 100, end: Math.round((t + 0.36) * 100) / 100 });
    t += 0.42;
    if (/[.?]$/.test(w) && words.length - first >= 6) {
      paragraphs.push({ start: words[first].start, end: words[words.length - 1].end, first, last: words.length - 1 });
      first = words.length;
      t += 1;
    }
  }
  if (first < words.length) paragraphs.push({ start: words[first].start, end: words[words.length - 1].end, first, last: words.length - 1 });
  return { note_id: id, words, paragraphs, text: DEMO_VOICE, language: "en", duration_sec: Math.ceil(t) };
}
/** A silent 8-bit WAV as long as the demo transcript (the browser preview has no recordings). */
export function demoAudio(): { mime: string; data: string } {
  const rate = 4000;
  const n = rate * Math.ceil(demoTranscript("x").duration_sec ?? 30);
  const b = new Uint8Array(44 + n).fill(128);
  const dv = new DataView(b.buffer);
  "RIFF".split("").forEach((c, i) => (b[i] = c.charCodeAt(0)));
  dv.setUint32(4, 36 + n, true);
  "WAVEfmt ".split("").forEach((c, i) => (b[8 + i] = c.charCodeAt(0)));
  dv.setUint32(16, 16, true); dv.setUint16(20, 1, true); dv.setUint16(22, 1, true); dv.setUint32(24, rate, true); dv.setUint32(28, rate, true);
  dv.setUint16(32, 1, true); dv.setUint16(34, 8, true);
  "data".split("").forEach((c, i) => (b[36 + i] = c.charCodeAt(0)));
  dv.setUint32(40, n, true);
  let bin = "";
  for (let i = 0; i < b.length; i += 0x8000) bin += String.fromCharCode(...b.subarray(i, i + 0x8000));
  return { mime: "audio/wav", data: btoa(bin) };
}

// `?configured` skips the first-run wizard in the browser preview (screenshots) and
// adds a few stars and notes to the demo week (app/public/demo)
const configured = typeof location !== "undefined" && new URLSearchParams(location.search).has("configured");
if (configured) {
  stars.add("2026-11-28").add("2026-11-25");
  const note = (d: string, kind: string, time: string, text: string, mood: string) =>
    notes.push({ note_id: `demo-${d}-${time}`, kind, source: kind === "voice" ? "android" : "windows", story_date: d, recorded_utc: `${d}T11:00:00Z`, time,
      duration_sec: kind === "voice" ? 102 : null, audio: null, text, mood, promises: [], corrections: [], language: "en", state: "ready" });
  note("2026-11-29", "voice", "18:02", DEMO_VOICE, "positive");
  Object.assign(notes[notes.length - 1], { audio: "demo.wav", timed: true });
  note("2026-11-29", "text", "21:40", "Tomorrow I will write the runbook.", "neutral");
  note("2026-11-26", "text", "01:10", "Masih melek, tapi dashboard-nya jadi. Besok tidur siang.", "mixed");
}
// `?missing` shows the "data folder not found" screen in the browser preview (screenshots)
let folderMissing = typeof location !== "undefined" && new URLSearchParams(location.search).has("missing");
const storage = { home: "C:\\Users\\you\\AppData\\Local\\PipeStory", previous: "" };
const state = { values: structuredClone(defaults), exists: configured, collector: false, paused: null as string | null, phonePaused: null as string | null };

function show(): ConfigShow {
  return {
    path: "C:\\Users\\you\\AppData\\Local\\PipeStory\\pipestory.toml",
    exists: state.exists,
    data_home: "C:\\Users\\you\\AppData\\Local\\PipeStory",
    ok: true,
    error: null,
    warnings: [],
    values: structuredClone(state.values),
    provider_defaults: {
      ollama: { base_url: "http://localhost:11434", model: "llama3.1:8b" },
      openai_compatible: { base_url: "https://api.openai.com/v1", model: "gpt-4o-mini" },
      anthropic: { base_url: "https://api.anthropic.com", model: "claude-sonnet-5-5", api_key_env: "ANTHROPIC_API_KEY" },
      none: { base_url: "", model: "template" },
    },
    stories_dir_effective: "C:\\Users\\you\\AppData\\Local\\PipeStory\\stories",
    api_key_stored: { openai_compatible: false, anthropic: false },
    cloud: { is_cloud: ["openai_compatible", "anthropic"].includes(state.values.llm.provider), approved: false },
  };
}

// 0.10.1 Settings pickers: a demo PC (apps used this week, installed programs, a phone)
const demoIcon = (color: string) =>
  `data:image/svg+xml;utf8,${encodeURIComponent(`<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 20 20"><rect width="20" height="20" rx="5" fill="${color}"/><path d="M5 10h10M10 5v10" stroke="white" stroke-width="2.4" stroke-linecap="round"/></svg>`)}`;
function pickDemo() {
  const h = 3600;
  return {
    busy: false, days: 90,
    apps: {
      recorded: [
        { key: "Code.exe", name: "VS Code", week_sec: 14 * h + 1200, total_sec: 120 * h },
        { key: "chrome.exe", name: "Chrome", week_sec: 7800, total_sec: 60 * h },
        { key: "Slack.exe", name: "Slack", week_sec: 2 * h, total_sec: 22 * h },
        { key: "Zoom.exe", name: "Zoom", week_sec: 1500, total_sec: 9 * h },
        { key: "EXCEL.EXE", name: "Excel", week_sec: 0, total_sec: 3 * h },
        { key: "WindowsTerminal.exe", name: "Windows Terminal", week_sec: 3 * h, total_sec: 30 * h },
      ],
      installed: [
        { key: "chrome.exe", name: "Google Chrome", icon: demoIcon("#2f6fdb") },
        { key: "Code.exe", name: "Visual Studio Code", icon: demoIcon("#2a9bb8") },
        { key: "KeePassXC.exe", name: "KeePassXC", icon: demoIcon("#23866a") },
        { key: "Spotify.exe", name: "Spotify" },
        { key: "msedge.exe", name: "Microsoft Edge" },
        { key: "CalculatorApp.exe", name: "Kalkulator Ceria" },
      ],
      phone: [
        { key: "com.instagram.android", name: "Instagram", week_sec: 4 * h, total_sec: 40 * h },
        { key: "com.whatsapp", name: "WhatsApp", week_sec: 3 * h, total_sec: 31 * h },
        { key: "com.kunzisoft.keepass.free", name: "KeePassDX", week_sec: 0, total_sec: 0 },
      ],
    },
    sites: [
      { key: "github.com", visits: 420, week_visits: 61 },
      { key: "stackoverflow.com", visits: 133, week_visits: 12 },
      { key: "youtube.com", visits: 210, week_visits: 40 },
      { key: "docs.python.org", visits: 64, week_visits: 9 },
      { key: "klikbca.com", visits: 8, week_visits: 1 },
    ],
  };
}

// story reel (reel.py): demo days with moments have a ready reel; "make" queues one
const reelQueued = new Set<string>();
function reelMock(sub: string, date: string, aspect: string) {
  const has = DEMO_MOMENTS.some((m) => m.story_date === date);
  const ready = has && !reelQueued.has(date) && date !== "2026-11-28";
  const files = ready ? { "9x16": { file: `reel-${date}-9x16.mp4`, bytes: 9_800_000, duration: 42 }, "16x9": { file: `reel-${date}-16x9.mp4`, bytes: 10_100_000, duration: 42 } } : {};
  if (sub === "make") reelQueued.add(date);
  if (sub === "save") return { ok: ready, path: `C:\\Users\\you\\AppData\\Local\\PipeStory\\exports\\reels\\reel-${date}-${aspect}.mp4` };
  const job = reelQueued.has(date) ? { id: "r1", state: "queued", pct: null, step: "", error: "" } : null;
  return { ok: true, date, has_moments: has, ready, stale: false, files, job, queued: sub === "make" };
}

export const mock = {
  demoAudio,
  buildFailure(): BuildFailure | null {
    return failShown() && failureOn ? FAILURE : null;
  },
  async heavy(action: string, extra: string[]): Promise<HeavyState> {
    const id = extra[extra.indexOf("--id") + 1];
    const job = heavyState.jobs.find((j) => j.id === id);
    if (action === "pause-all" || action === "resume-all") heavyState.paused_all = action === "pause-all";
    else if (job && action === "pause") job.state = "paused";
    else if (job && action === "resume") job.state = "queued";
    else if (job && action === "remove") heavyState.jobs = heavyState.jobs.filter((j) => j !== job);
    else if (action === "config") {
      const w = extra[extra.indexOf("--when") + 1];
      if (w) heavyState.settings.when = w as HeavyState["settings"]["when"];
    }
    return structuredClone(heavyState);
  },
  async cli<T>(args: string[], stdin?: string): Promise<{ code: number; data: T }> {
    const [cmd, sub] = args;
    if (cmd === "mode" || cmd === "portfolio" || cmd === "learner") return modesMock<T>(args, stdin);  // M7
    if (cmd === "stats") return statsMock<T>(args);  // 0.11
    if (cmd === "bets") return { code: 0, data: betsMock(args) as T };  // F2
    if (cmd === "ratings") return { code: 0, data: ratingsMock(args) as T };  // I1
    if (cmd === "todos") return { code: 0, data: todosMock(args) as T };  // 0.24
    if (cmd === "photos" && sub !== "list" && sub !== "remove") return { code: 0, data: photosMock(args, stdin) as T };  // 0.13
    let data: unknown = {};
    if (cmd === "config" && sub === "show") data = show();
    else if (cmd === "config" && sub === "save") {
      const v = JSON.parse(stdin || "{}") as SettingsValues;
      // the few checks the browser preview can show (the real ones are in the pipeline)
      const errors: Record<string, string> = {};
      if (!/^(system|UTC|[+-]\d\d:\d\d)$/.test(v.timezone ?? "")) errors.timezone = 'Use "system", "UTC" or an offset like +07:00.';
      if ((v.profile?.name ?? "").length > 200) errors["profile.name"] = "At most 200 characters.";
      if ((v.denylist_domains ?? []).some((d) => !/^[\w*.-]+\.[a-z*]{2,}$/i.test(d))) errors.denylist_domains = "One website per line, like mybank.example.";
      if (!Object.keys(errors).length) {
        state.values = v;
        state.exists = true;
      }
      data = { ok: !Object.keys(errors).length, errors };
    } else if (cmd === "config" && sub === "reset") {
      state.values = structuredClone(defaults);
      data = { ok: true, backup: null };
    } else if (cmd === "llm-check") data = { ok: false, code: 1, message: "Demo mode: the storyteller check runs in the PipeStory app." };
    else if (cmd === "llm-models") data = { ok: true, models: ["llama3.1:8b"], message: "demo" };
    else if (cmd === "health")
      data = {
        today: new Date().toISOString().slice(0, 10),
        data_home: "C:\\Users\\you\\AppData\\Local\\PipeStory",
        checks: [
          { id: "settings", label: "Settings file", status: "ok", detail: "demo", fix: "" },
          { id: "today_data", label: "Today's activity", status: "warn", detail: "demo mode", fix: "Open the PipeStory app." },
          ...(failShown() && failureOn ? [{ id: "build", label: "Morning episode", status: "fail", detail: `${FAILURE.date} was not built, even after ${FAILURE.tries} tries. ${FAILURE.why}`, fix: "Press “Try again”. If it keeps failing, check the Storyteller settings.", more: `${FAILURE.at}\n${FAILURE.reason}`, retry: FAILURE.date }] : []),
        ],
      };
    else if (cmd === "run" && args.includes("--force") && failShown()) { failureOn = false; data = { ok: true }; }
    else if (cmd === "notes" && sub === "list" && args[2] === "--days") data = { date: "", days: Number(args[3]), notes: [...notes] };
    else if (cmd === "notes" && sub === "list") data = { date: args[3], notes: notes.filter((n) => n.story_date === args[3]) };
    else if (cmd === "notes" && sub === "add") {
      const text = (stdin || "").trim();
      notes.push({
        note_id: `demo-${notes.length + 1}`, kind: args[5], source: "windows", story_date: args[3], recorded_utc: new Date().toISOString(),
        time: new Date().toTimeString().slice(0, 5), duration_sec: null, audio: null, text: text || "(a voice note in the demo)",
        mood: /happy|great|proud|senang/i.test(text) ? "positive" : "neutral", promises: text.match(/tomorrow[^.]*\./i) ?? [], corrections: [],
        language: "en", state: "ready",
      });
      data = { ok: true, note_id: `demo-${notes.length}` };
    } else if (cmd === "notes" && sub === "transcript") data = demoTranscript(args[3]);
    else if (cmd === "notes" && sub === "delete") {
      const i = notes.findIndex((n) => n.note_id === args[3]);
      if (i >= 0) notes.splice(i, 1);
      data = { ok: i >= 0 };
    } else if (cmd === "notes" && sub === "process") data = { notes: notes.length, transcribed: 0, insights: 0, needs_conversion: [], needs_model: false, errors: [] };
    else if (cmd === "lookback" && sub === "onthisday")
      data = { date: args[3], episodes: configured && args[3] === "2026-11-29" ? [{ date: "2025-11-29", episode_no: 1, title: "The Day Airflow Learned Your Name", dek: "", voice: "noir", years_ago: 1 }] : [],
        stars: { episode: stars.has(args[3]), acts: [] } };
    else if (cmd === "lookback" && sub === "agotoday")
      data = { date: "today", ago: configured ? [{ date: "2026-10-29", episode_no: 1, title: "A Month in the Making", dek: "", voice: "roast", kind: "month", n: 1 }] : [] };
    else if (cmd === "resume") data = configured ? DEMO_RESUME : { show: false, today: "2026-11-29" };
    else if (cmd === "search") {
      const q = String(sub ?? "").toLowerCase();
      const found = [
        ...Object.entries(DEMO_TITLES).map(([d, ti]) => ({ date: d, episode_no: Number(d.slice(8)) - 22, title: ti, kind: "title", kinds: ["title"], snippet: ti })),
        { date: "2026-11-24", episode_no: 1, title: "Wikipedia, Again", kind: "story", kinds: ["story"], snippet: "… Then Wikipedia, twice, because one distributed-systems rabbit hole is never enough. …" },
      ];
      data = { query: q, results: found.filter((h) => q && `${h.title} ${h.snippet}`.toLowerCase().includes(q)) };
    } else if (cmd === "lookback" && sub === "periods") data = { weeks: [{ key: "2026-W48", episodes: 2 }], months: [{ key: "2026-11", episodes: 2 }], years: [{ key: "2026", episodes: 2 }] };
    else if (cmd === "lookback" && sub === "shelf")
      data = { shelf: [...stars].map((d) => ({ date: d, episode_no: Number(d.slice(8)) - 22, title: DEMO_TITLES[d] ?? "A starred day", dek: "A day worth keeping.", voice: "roast", beat_id: null, starred_at: "" })) };
    else if (cmd === "lookback" && sub === "summary")
      data = { kind: args[2].slice(2), key: args[3], label: args[3], from: "", to: "", title: "The Week the Tabs Lost", arc: "A demo recap.", writer: "template",
        episode_count: 2, screen_time: "9h", episodes: [], best_focus: null, biggest_comeback: null, recurring_cast: [], proud_moments: [] };
    else if (cmd === "reel") data = reelMock(sub, args[args.indexOf("--date") + 1], args[args.indexOf("--aspect") + 1]);
    else if (cmd === "moments" && sub === "set") data = { ok: true };
    else if (cmd === "moments" && sub === "list") data = { moments: [...DEMO_MOMENTS].sort((a, b) => String(b.story_date).localeCompare(String(a.story_date))) };
    else if (cmd === "moments" && sub === "meme") {
      const m = DEMO_MOMENTS.find((x) => x.moment_id === args[args.indexOf("--id") + 1]);
      data = m ? { ok: true, top: String(m.title), bottom: "This is fine.", source: "template", photos: { [`p${DEMO_MOMENTS.indexOf(m)}`]: true } } : { ok: false, message: "no such moment" };
    }
    else if (cmd === "star") {
      if (args.includes("--off")) stars.delete(args[2]); else stars.add(args[2]);
      data = { ok: true };
    } else if (cmd === "style" && sub === "show") {
      const lang = args[3] ?? "en";
      data = { lang, text: "", card: null, excerpts: [], off_for: [], path: `C:\\Users\\you\\AppData\\Local\\PipeStory\\style\\${lang}.md` };
    } else if (cmd === "style" && sub === "transcripts") data = { transcripts: [] };
    else if (cmd === "soul" && sub === "list") {
      const b = (slug: string, description: string) => ({ slug, name: slug, description, personality: "", always: [], never: [], avoid_topics: [], examples: [], emoji: false, language: "", version: 1, builtin: true });
      data = { folder: "C:\\Users\\you\\AppData\\Local\\PipeStory\\souls", souls: [b("roast", "Affectionate teasing"), b("coach", "Encouraging"), b("noir", "A detective story"),
        { ...b("mbak-senja", "Penyiar radio malam yang membacakan harimu seperti request lagu"), name: "Mbak Senja", language: "id", version: 3, builtin: false }] };
    } else if (cmd === "storage" && sub === "info")
      data = { home: storage.home, default_home: "C:\\Users\\you\\AppData\\Local\\PipeStory", fixed_by_env: false, previous: storage.previous,
        usage: { raw: 412_000_000, audio: 96_500_000, shots_chosen: 58_200_000, shots_unchosen: 231_000_000, total: 1_030_000_000 }, free: 182_000_000_000,
        retention: { raw_days: state.values.retention_bronze_days ?? 30, audio_days: state.values.voice?.keep_audio_days ?? 30,
          unchosen_days: state.values.screenshots?.keep_unchosen_days ?? 0, chosen_days: state.values.screenshots?.keep_chosen_days ?? 0 } };
    else if (cmd === "storage" && sub === "delete-old") { storage.previous = ""; data = { ok: true }; }
    else if (cmd === "export") data = { ok: true, path: "C:\\Users\\you\\AppData\\Local\\PipeStory\\exports\\pipestory.pdf", episodes: 2, pages: 6 };
    else if (cmd === "pick" && sub === "sources") data = pickDemo();
    else if (cmd === "voice") data = { ready: true, model: "small", model_label: "small (488 MB, recommended)", download_mb: 0, models: {}, installed_models: ["small"] };
    else data = { ok: true, message: "demo" };
    return { code: 0, data: data as T };
  },
  photo: photoMock,
  async collector(action: "status" | "start" | "stop"): Promise<CollectorState> {
    if (action === "start") state.collector = true;
    if (action === "stop") state.collector = false;
    return mock.status();
  },
  status(): CollectorState {
    return {
      running: state.collector, exe: "pipestory-collector.exe", log: "logs\\collector.log", wanted: state.collector, restarts: 0,
      paused: state.paused !== null, paused_until: state.paused || null, pause_label: state.paused === null ? null : "Paused",
      phone_paused: state.phonePaused !== null, phone_paused_until: state.phonePaused || null, phone_paired: true,
    };
  },
  /** minutes -1 = resume; null = until resumed (kept as ""), else an ISO end */
  async pause(minutes: number | null, scope: "both" | "pc" | "phone" = "both"): Promise<CollectorState> {
    const v = minutes === -1 ? null : minutes ? new Date(Date.now() + minutes * 60000).toISOString() : "";
    if (scope !== "phone") state.paused = v;
    if (scope !== "pc") state.phonePaused = v;
    return mock.status();
  },
  dataFolderState() {
    return { missing: folderMissing, path: "D:\\PipeStory", default_path: "C:\\Users\\you\\AppData\\Local\\PipeStory" };
  },
  dataFolderUse() { folderMissing = false; },
  /** The browser preview of "Move data folder": a short fake copy. */
  async storageMove(target: string, progress: (pct: number) => void): Promise<{ ok: boolean; home?: string; error?: string; reused_incomplete?: boolean }> {
    if (/^C:\\Users\\you\\AppData\\Local\\PipeStory/i.test(target)) return { ok: false, error: "The new folder cannot be inside the current data folder." };
    for (let i = 1; i <= 10; i++) { await new Promise((r) => setTimeout(r, 120)); progress(i * 10); }
    storage.previous = storage.home;
    storage.home = target;
    return { ok: true, home: target };
  },
  async job(args: string[], onLine: (l: string) => void): Promise<JobResult> {
    onLine(`demo: pipestory ${args.join(" ")}`);
    return { code: 0, stderr: "" };
  },
};
