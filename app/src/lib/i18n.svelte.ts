/// <reference types="vite/client" />
// Languages (docs/I18N.md). One translation file per language,
// pipeline/pipestory/locales/<code>.json, shared by this app, the phone app, the
// tray (Rust) and the pipeline (Python). Adding a language = adding one file.
//
// `t("ui.health.title")`, `t("ui.lookback.episodes", { count: 3 })` (plural objects
// {one, other} chosen with Intl.PluralRules), `{name}` placeholders.
// `i18n.lang` is reactive: components re-render when the language changes.

type Catalog = Record<string, unknown>;

const files = import.meta.glob<Catalog>("../../../pipeline/pipestory/locales/*.json", { eager: true, import: "default" });

export const CATALOGS: Record<string, Catalog> = {};
for (const [path, data] of Object.entries(files)) {
  const code = /([\w-]+)\.json$/.exec(path)?.[1];
  if (code) CATALOGS[code] = data;
}

export const DEFAULT = "en";

/** Languages with a translation file, English first: [{code, name}]. */
export const LANGS: { code: string; name: string }[] = Object.keys(CATALOGS)
  .sort((a, b) => (a === DEFAULT ? -1 : b === DEFAULT ? 1 : a.localeCompare(b)))
  .map((code) => ({ code, name: String((CATALOGS[code].meta as Catalog).name) }));

export const i18n = $state({ lang: DEFAULT });

/** "id-ID", "in", "id_ID" -> "id"; unknown -> null. */
export function normalize(code: string | null | undefined): string | null {
  if (!code) return null;
  let c = String(code).trim().toLowerCase().replace("_", "-").split(".")[0].split("-")[0];
  if (c === "in") c = "id"; // Android's old code for Indonesian
  return c in CATALOGS ? c : null;
}

/** The first supported language of the system (Windows or Android display language). */
export function detect(langs?: readonly string[]): string {
  const list = langs ?? (typeof navigator !== "undefined" ? (navigator.languages?.length ? navigator.languages : [navigator.language]) : []);
  for (const l of list) {
    const n = normalize(l);
    if (n) return n;
  }
  return DEFAULT;
}

/** A setting ("auto" or a code) -> a language code. */
export function resolve(pref: string | null | undefined, langs?: readonly string[]): string {
  return normalize(pref && pref !== "auto" ? pref : null) ?? detect(langs);
}

export function setLang(code: string | null | undefined): string {
  const n = normalize(code) ?? DEFAULT;
  i18n.lang = n;
  if (typeof document !== "undefined") document.documentElement.lang = bcp47(n);
  return n;
}

function lookup(code: string, key: string): unknown {
  let cur: unknown = CATALOGS[code];
  for (const part of key.split(".")) {
    if (!cur || typeof cur !== "object" || !(part in (cur as Catalog))) return undefined;
    cur = (cur as Catalog)[part];
  }
  return cur;
}

export function bcp47(code: string = i18n.lang): string {
  return String(lookup(code, "meta.bcp47") ?? code);
}

const plurals = new Map<string, Intl.PluralRules>();
function pluralCategory(code: string, n: number): string {
  if (lookup(code, "meta.plural") === "other") return "other";
  let p = plurals.get(code);
  if (!p) plurals.set(code, (p = new Intl.PluralRules(bcp47(code))));
  return p.select(n);
}

function fill(text: string, params?: Record<string, unknown>): string {
  if (!params) return text;
  return text.replace(/\{(\w+)\}/g, (m, k) => (k in params && params[k] !== undefined && params[k] !== null ? String(params[k]) : m));
}

/** The raw value (string, list, object) in `lang` (default: the app language), English as fallback. */
export function raw<T = unknown>(key: string, lang?: string | null): T {
  const code = normalize(lang) ?? i18n.lang;
  const v = lookup(code, key);
  return (v === undefined ? lookup(DEFAULT, key) : v) as T;
}

export function has(key: string, lang?: string | null): boolean {
  return lookup(normalize(lang) ?? i18n.lang, key) !== undefined || lookup(DEFAULT, key) !== undefined;
}

/** Translate `key`; missing keys fall back to English, then to the key (CI keeps that from happening). */
export function t(key: string, params?: Record<string, unknown>, lang?: string | null): string {
  let code = normalize(lang) ?? i18n.lang;
  let v = lookup(code, key);
  if (v === undefined) {
    v = lookup(DEFAULT, key);
    code = DEFAULT;
  }
  if (v === undefined) return key;
  if (v && typeof v === "object" && !Array.isArray(v)) {
    const forms = v as Record<string, string>;
    const n = Number(params?.count ?? 0);
    v = forms[pluralCategory(code, n)] ?? forms.other ?? "";
  }
  return fill(String(v), params);
}

/** A `t` bound to one language (episode text follows the episode's own language). */
export function tl(lang?: string | null) {
  return (key: string, params?: Record<string, unknown>) => t(key, params, lang ?? undefined);
}

/** Minutes -> "2h 9m" (English) / "2 j 9 m" (Indonesian short) / "2 jam 9 menit" (long). */
export function fmtMinutes(min: number, lang?: string | null, style: "short" | "long" = "short"): string {
  const m = Math.max(0, Math.round(min));
  const h = Math.floor(m / 60), mm = m % 60;
  const f = raw<Record<string, string>>(`meta.duration.${style}`, lang);
  return fill(h && mm ? f.hm : h ? f.h : f.m, { h, m: mm });
}

export function fmtNumber(n: number, lang?: string | null): string {
  return new Intl.NumberFormat(bcp47(normalize(lang) ?? i18n.lang)).format(n);
}

/** "2026-11-27" -> a date in the app language (`opts` as Intl.DateTimeFormat). */
export function fmtDate(iso: string, opts: Intl.DateTimeFormatOptions, lang?: string | null): string {
  const d = new Date(iso.length === 10 ? `${iso}T12:00:00` : iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleDateString(bcp47(normalize(lang) ?? i18n.lang), opts);
}

/** An ISO UTC timestamp -> local date and time in the app language. */
export function fmtDateTime(iso: string | null | undefined, lang?: string | null): string {
  if (!iso) return "";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleString(bcp47(normalize(lang) ?? i18n.lang), { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
}

/** An ISO UTC timestamp -> "14:30" today, else with the date. */
export function fmtWhen(iso: string | null | undefined, lang?: string | null): string {
  if (!iso) return "";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  const tag = bcp47(normalize(lang) ?? i18n.lang);
  const time = d.toLocaleTimeString(tag, { hour: "2-digit", minute: "2-digit", hour12: false });
  return d.toDateString() === new Date().toDateString() ? time : `${d.toLocaleDateString(tag, { day: "numeric", month: "short" })}, ${time}`;
}

/** Messages from native code arrive as `i18n:<key>|<json params>`; anything else is shown as is. */
export function tmsg(message: unknown): string {
  const s = String(message ?? "").replace(/^Error: /, "");
  const m = /^i18n:([\w.]+)(?:\|(.*))?$/s.exec(s.trim());
  if (!m) return s;
  let params: Record<string, unknown> | undefined;
  try {
    params = m[2] ? JSON.parse(m[2]) : undefined;
  } catch {
    params = undefined;
  }
  return t(m[1], params);
}

/** A message to show later (status lines, toasts, live regions): stored as key + params
 *  and translated when shown, so it follows a language switch. tools/i18n_check.py
 *  rejects `status = t(...)` (a string frozen in the language of that moment). */
export interface Msg {
  key: string;
  params?: Record<string, unknown>;
}

export function msg(key: string, params?: Record<string, unknown>): Msg {
  return { key, params };
}

/** Show a stored message: Msg -> text in the current language; plain text (an error from
 *  the pipeline, already in the app language) as it is. */
export function tm(m: Msg | string | null | undefined): string {
  if (!m) return "";
  return typeof m === "string" ? m : t(m.key, m.params);
}
