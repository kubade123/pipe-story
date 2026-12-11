// Shape of the episode JSON written by the pipeline (pipestory.episode/1):
// episodes/YYYY-MM-DD.json and episodes/index.json under the data folder.

/** "roast" | "coach" | "noir", or the file name (slug) of one of the owner's souls. */
export type Voice = string;
export const BUILTIN_VOICES = ["roast", "coach", "noir"] as const;

/** A storyteller (`pipestory soul list|show`); built-ins have builtin: true. */
export interface Soul {
  slug: string;
  name: string;
  description: string;
  personality: string;
  always: string[];
  never: string[];
  avoid_topics: string[];
  examples: string[];
  emoji: boolean;
  language: string;
  version: number;
  builtin: boolean;
  hash?: string;
  path?: string;
  errors?: Record<string, string>;
}
export type SoulDraft = Omit<Soul, "builtin" | "hash" | "path" | "errors"> & { builtin?: boolean };
export interface SoulSaveResult {
  ok: boolean;
  errors: Record<string, string>;
  soul?: Soul;
}
export type Role = "hero" | "villain" | "temptation" | "sidekick" | "place" | "extra";

export interface CastMember {
  cast_id: string;
  name: string;
  role: Role;
  line: string;
}

export interface Act {
  beat_id: string;
  kicker: string;
  heading: string;
  paragraphs: string[];
  highlights: string[];
  receipts: string[];
}

/** 0.18: another angle on the day, after the story (energy, avoidance, patterns, small wins, influences, zoom out). */
export type LensId = "energy" | "avoidance" | "patterns" | "small_wins" | "influences" | "zoom_out";
export interface Lens {
  lens_id: LensId;
  heading: string;
  paragraphs: string[];
  /** anything beyond the facts, marked as a guess */
  guess?: string;
  receipts: string[];
}
/** 0.18: the person's own words (a note or a picture caption), quoted and answered. */
export interface OwnWords {
  source: "note" | "photo";
  quote: string;
  reply: string;
}

export interface Beat {
  beat_id: string;
  type: string;
  start: string;
  end: string;
}

/** [start_min, end_min, app_key | null, state], minutes after the day start (04:00). */
export type StripSegment = [number, number, string | null, string];

/** A generated snapshot card (M3) or, from M5, a chosen screenshot. */
export interface PhotoLine {
  label: string;
  icon: string | null;
  value: string | null;
}

export interface Photo {
  beat_id: string;
  /** "mine": one of the owner's own pictures (0.13, `pipestory photos mine`), shown in the app only */
  kind: "tabs" | "switch" | "away" | "file" | "moon" | "focus" | "shot" | "mine";
  source: "card" | "shot" | "mine";
  time: string;
  big: string;
  lines: PhotoLine[];
  caption: string;
  app?: string | null;
  image?: string | null;
  shot_id?: string;
  photo_id?: string;
  animated?: boolean;
}

/** 0.13: one of the owner's own pictures (`pipestory photos mine`). */
export interface MyPhoto {
  photo_id: string;
  file: string;
  source: "file" | "drop" | "paste" | "gamebar";
  taken_local: string;
  taken_from: "exif" | "file";
  /** the act it sits next to: the owner's choice ("owner") or by taken time ("time"); null without acts */
  beat_id: string | null;
  placed_by: "owner" | "time";
  caption: string;
  width: number;
  height: number;
  animated: boolean;
}

/** 0.13: a screenshot in the Xbox Game Bar captures folder from this story day. */
export interface PhotoSuggestion {
  name: string;
  taken_local: string;
  thumb?: string | null;
}

export interface MyPhotos {
  date: string;
  max: number;
  photos: MyPhoto[];
  suggestions: PhotoSuggestion[];
  gamebar: boolean;
}

/** One listen of the day's soundtrack (0.15). */
export interface Track {
  title: string;
  artist: string | null;
  app: string;
  app_key?: string | null;
  device: "pc" | "phone";
  start: string;
  end: string;
  minutes: number;
  beat_id: string | null;
  kind: "music" | "other";
}

export interface Soundtrack {
  show: "story" | "list";
  listened: string;
  tracks: Track[];
  top_artists: string[];
}

/** 0.25: the episode's movie-poster data, picked by the pipeline (absent before 0.25: computed on open). */
export interface Poster {
  genre: "thriller" | "comedy" | "drama" | "action" | "mystery" | "horror" | "slice_of_life" | "documentary";
  tagline: string;
  rule?: string;
  tagline_source?: "narrator" | "template";
}

/** One moment of a day (pipeline/pipestory/moments.py): a time range picked by fixed rules, with words from the storyteller. */
export type MomentKind = "best" | "funny" | "comeback" | "late_night" | "gaming" | "learned" | "starred";
export type MomentMedia =
  | { type: "photo"; photo: Photo }
  | { type: "voice"; note_id: string; from_sec: number; to_sec: number; quote: string }
  | { type: "song"; title: string; artist: string | null };
export interface Moment {
  moment_id: string;
  story_date: string;
  kind: MomentKind;
  start: string;
  end: string;
  title: string;
  caption: string;
  score: number;
  state: "auto" | "starred" | "discarded";
  beat_id?: string | null;
  media: MomentMedia[];
  signals?: string[];
  added_by?: "owner";
}

export interface Episode {
  schema: string;
  story_date: string;
  /** 0.17: several episodes a day. `part` 1.. and `episode_id` (the day, plus `-pN` for the later ones); absent before 0.17. */
  part?: number;
  episode_id?: string;
  /** "12:00-16:00" when the episode tells only a span of its day */
  window_label?: string;
  episode_no: number;
  date_label: string;
  weekday: string;
  mode: string;
  voice: Voice;
  /** The story language (absent before 0.7: English). */
  language?: string;
  /** A custom storyteller: its name, and the hash/version of the soul text used. */
  soul?: { slug: string; name: string; hash: string; version: number; emoji?: boolean } | null;
  preview?: boolean;
  quiet_day: boolean;
  title: string;
  dek: string;
  hook: string;
  previously_on: string;
  cast: CastMember[];
  cast_details: Record<string, { kind?: string; appearances?: number; episodes_in_this_role?: number }>;
  acts: Act[];
  in_your_words?: OwnWords[];
  lenses?: Lens[];
  /** a question to sit with tonight */
  question?: string;
  /** 0.18: "standard" (~6 min read) or "deep" (~10 min, the owner pressed Go deeper) */
  depth?: "standard" | "deep";
  /** false on quiet days: nothing to go deeper into */
  can_go_deeper?: boolean;
  next_time: { heading: string; body: string; prediction: string; bet?: { kind: string; app?: string } };
  learned: string[];
  stats: { id?: string; label: string; value: string; min?: number }[];
  /** the day's moments (auto + starred; discarded ones are left out) */
  moments?: Moment[];
  top_apps: { name: string; time: string }[];
  /** Android companion: the phone's top apps (absent when no phone is paired). */
  phone_top_apps?: { name: string; time: string }[];
  /** 0.15 music: what played today (absent with `[music] show = "off"` or no music). */
  soundtrack?: Soundtrack | null;
  /** weekly boss fight (absent when off, or before the week has 2 days of data) */
  boss?: BossState | null;
  beats: Beat[];
  strip: StripSegment[];
  photos?: Photo[];
  validation_status: "passed" | "retried" | "template";
  poster?: Poster;
  fallback_reason: string | null;
  provider: string | null;
  model: string | null;
  coverage_pct: number | null;
  secrets_sent: number;
  markdown_path: string;
  generated_at: string;
}

export interface BossLine { kind: "hit" | "bonus" | "heal"; hp: number; time: string; minutes: number; what: string }
export interface BossState {
  boss: { cast_id: string; kind: string; ref: string; name: string };
  hp: number;
  max_hp: number;
  week_start: string;
  week_end: string;
  today: { damage: number; heal: number; lines: BossLine[] };
  result: "won" | "fled" | null;
}
/** the Home card: the boss as of this episode */
export interface IndexBoss { name: string; cast_id: string; hp: number; result: "won" | "fled" | null }

export interface IndexEntry {
  /** 0.17: the episode's id: the day, plus `-pN` for the day's later episodes (absent before 0.17: use `story_date`) */
  id?: string;
  part?: number;
  /** how many episodes the day has */
  parts?: number;
  /** "12:00-16:00" when the episode tells only a span of its day */
  window?: string | null;
  story_date: string;
  episode_no: number;
  title: string;
  dek: string;
  date_label: string;
  voice: Voice;
  validation_status: string;
  markdown_path: string;
  file: string;
  language?: string;
  /** a custom storyteller's name (the phone shows it in the list) */
  soul_name?: string | null;
  // 0.9 feed (absent in indexes written before 0.9: rows then show title and dek only)
  quiet_day?: boolean;
  /** "7h 42m": the day's screen time as the episode shows it */
  screen?: string | null;
  screen_min?: number | null;
  /** the thumbnail: the day's chosen screenshot, else its first snapshot card */
  photo?: IndexPhoto | null;
  poster?: Poster | null;
  /** the recurring cast of the day (not "You") */
  cast?: { cast_id: string; name: string; role: Role }[];
  acts?: number;
  boss?: IndexBoss | null;
  /** phone: an episode or one of its acts is starred on the PC */
  starred?: boolean;
}

export interface IndexPhoto {
  kind: Photo["kind"];
  source: "card" | "shot";
  big?: string;
  caption?: string;
  app?: string | null;
  image?: string | null;
  beat_id?: string;
  lines?: { label: string }[];
}

/** `pipestory notes list --date D --json` (scrubbed text only). */
export interface Note {
  note_id: string;
  /** file name stem (`note-<time>-<hex>`); sent by the PC's sync service for the phone */
  stem?: string;
  kind: "voice" | "text";
  source: string;
  story_date: string;
  recorded_utc: string;
  time: string;
  duration_sec: number | null;
  audio: string | null;
  text: string | null;
  mood: "positive" | "negative" | "mixed" | "neutral" | null;
  promises: string[];
  corrections: string[];
  language: string | null;
  state: "ready" | "processing" | "needs_conversion" | "audio_deleted";
  /** the transcript has word timing (synced player available) */
  timed?: boolean;
}

export interface TranscriptWord { w: string; start: number; end: number }
export interface TranscriptParagraph { start: number; end: number; first: number; last: number }
export interface NoteTranscript {
  note_id: string;
  words: TranscriptWord[];
  paragraphs: TranscriptParagraph[];
  text: string;
  language: string | null;
  duration_sec: number | null;
}

/** The phone's read-only view of a day's notes, answered by the PC through the sync service
 *  (the desktop reads them with the pipeline CLI, which does not exist on a phone). */
export interface NotesSource {
  list(date: string): Promise<Note[]>;
  words(date: string, stem: string): Promise<{ words: TranscriptWord[]; language: string | null }>;
  /** `data`: base64; or `url`, a file URL the player streams (no base64 through the bridge).
   *  `inline`: ask for `data` even if a `url` is possible (the fallback when the URL does not play). */
  audio(date: string, file: string, inline?: boolean): Promise<{ mime: string; data?: string; url?: string }>;
}

export interface NotesProcessResult {
  notes: number;
  transcribed: number;
  insights: number;
  needs_conversion: string[];
  needs_model: boolean;
  errors: string[];
}

export interface VoiceStatus {
  ready: boolean;
  model: string;
  model_label: string;
  download_mb: number;
  models: Record<string, string>;
  installed_models: string[];
  message?: string;
}

/** `pipestory new-episode --json`: the Home button "Build new episode" (0.17). */
export interface NewEpisodeAnswer {
  ok: boolean;
  action: "built" | "too_little" | "no_data" | "failed";
  date?: string;
  id?: string;
  title?: string;
  window?: string;
  since?: string;
  minutes?: number;
  needed_minutes?: number;
  message?: string;
}
