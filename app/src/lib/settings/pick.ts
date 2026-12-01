// 0.10.1 Settings pickers: the pure part (no Svelte). The pipeline answers
// `pipestory pick sources` with separate lists (apps the owner used, programs installed on
// this PC, phone apps; Chrome sites); here they are merged into one list per kind,
// searched (type-ahead over the name and the exe/package/domain, case- and
// diacritics-insensitive) and a typed custom entry is checked the way the pipeline will
// read it. Everything stays on this PC.

export type PickKind = "apps" | "sites";

export interface RawApp { key: string; name: string; week_sec?: number; total_sec?: number; last_seen?: string | null; icon?: string }
export interface RawSite { key: string; name?: string; visits?: number; week_visits?: number; last_seen?: string | null }
export interface PickSources {
  apps: { recorded: RawApp[]; installed: RawApp[]; phone: RawApp[] };
  sites: RawSite[];
  busy?: boolean;
  days?: number;
}

export interface PickItem {
  key: string;
  name: string;
  /** other names it is known by (a friendly name and the Start menu's), for the search */
  aliases: string[];
  icon?: string;
  phone: boolean;
  installed: boolean;
  /** seen in the owner's own data (last 90 days) */
  recorded: boolean;
  week_sec: number;
  total_sec: number;
  visits: number;
  week_visits: number;
}

/** Lower case without accents: "Café" and "cafe" match, "İ" and "i" too. */
export function fold(s: string): string {
  return s.normalize("NFKD").replace(/\p{M}/gu, "").toLowerCase().replace(/ı/g, "i");
}

const lc = (s: string) => s.toLowerCase();
export const same = (a: string, b: string) => lc(a.trim()) === lc(b.trim());
export const isPattern = (s: string) => /[*?]/.test(s);

function blank(key: string, name: string): PickItem {
  return { key, name: name || key, aliases: [], phone: false, installed: false, recorded: false, week_sec: 0, total_sec: 0, visits: 0, week_visits: 0 };
}

/** One list of apps: the same exe (any case) once. The name Windows shows wins (the
 *  Start menu's), the others stay searchable; time used adds up; a phone app keeps its
 *  phone badge. `phone: false` leaves phone apps out (screenshots are PC only). */
export function mergeApps(src: PickSources["apps"] | undefined, opts: { phone?: boolean } = {}): PickItem[] {
  const by = new Map<string, PickItem>();
  const add = (a: RawApp, kind: "recorded" | "installed" | "phone") => {
    if (!a?.key) return;
    const k = lc(a.key);
    let it = by.get(k);
    if (!it) {
      it = blank(a.key, a.name);
      by.set(k, it);
    } else if (a.name && !same(a.name, it.name) && !it.aliases.some((x) => same(x, a.name))) {
      if (kind === "installed") {
        it.aliases.push(it.name);
        it.name = a.name;
      } else it.aliases.push(a.name);
    }
    if (kind === "installed") it.installed = true;
    else it.recorded = true;
    if (kind === "phone") it.phone = true;
    it.icon ??= a.icon;
    it.week_sec += a.week_sec ?? 0;
    it.total_sec += a.total_sec ?? 0;
  };
  for (const a of src?.recorded ?? []) add(a, "recorded");
  if (opts.phone !== false) for (const a of src?.phone ?? []) add(a, "phone");
  for (const a of src?.installed ?? []) add(a, "installed");
  return rank([...by.values()]);
}

/** Sites by domain (www. folded), most visited first. */
export function mergeSites(src: RawSite[] | undefined): PickItem[] {
  const by = new Map<string, PickItem>();
  for (const s of src ?? []) {
    const key = cleanDomain(s?.key ?? "");
    if (!key) continue;
    const it = by.get(key) ?? blank(key, key);
    it.recorded = true;
    it.visits += s.visits ?? 0;
    it.week_visits += s.week_visits ?? 0;
    by.set(key, it);
  }
  return rank([...by.values()]);
}

/** Default order: used this week, then in the 90 days, then visited, then A-Z. */
function rank(items: PickItem[]): PickItem[] {
  return items.sort((a, b) => b.week_sec - a.week_sec || b.total_sec - a.total_sec || b.week_visits - a.week_visits || b.visits - a.visits
    || Number(b.recorded) - Number(a.recorded) || fold(a.name).localeCompare(fold(b.name)));
}

/** How well `q` (folded) fits one text: 0 starts it, 1 starts a word, 2 inside, -1 no. */
function score(text: string, q: string): number {
  const f = fold(text);
  const i = f.indexOf(q);
  if (i < 0) return -1;
  if (i === 0) return 0;
  return /[\s._\-()/]/.test(f[i - 1]) ? 1 : 2;
}

/** Type-ahead: items whose name, other names or exe/domain contain the query; the best
 *  fits first, then the usual order. An empty query lists everything in that order. */
export function search(items: PickItem[], query: string): PickItem[] {
  const q = fold(query.trim());
  if (!q) return items;
  const hits: [number, number, PickItem][] = [];
  items.forEach((it, i) => {
    // a name fits better than the exe/package/domain ("c": Code before com.instagram)
    const k = score(it.key, q);
    const s = [...[it.name, ...it.aliases].map((x) => score(x, q)), k < 0 ? -1 : k + 1].filter((x) => x >= 0);
    if (s.length) hits.push([Math.min(...s), i, it]);
  });
  return hits.sort((a, b) => a[0] - b[0] || a[1] - b[1]).map((h) => h[2]);
}

/** The case-insensitive glob of pipestory.patterns (`*` anything, `?` one character). */
export function glob(pattern: string, text: string): boolean {
  const re = "^" + [...lc(pattern)].map((c) => (c === "*" ? ".*" : c === "?" ? "." : c.replace(/[.+^${}()|[\]\\]/g, "\\$&"))).join("") + "$";
  return new RegExp(re, "s").test(lc(text));
}

/** Does a saved entry cover this item (as the pipeline matches it)? */
export function covers(entry: string, key: string, kind: PickKind): boolean {
  const e = lc(entry.trim()), k = lc(key);
  if (!e) return false;
  if (isPattern(e)) return glob(e, k);
  return kind === "sites" ? k === e || k.endsWith("." + e) : k === e;
}

// ------------------------------------------------------------- custom entries --

const R_PACKAGE = /^[A-Za-z][\w]*(\.[A-Za-z0-9_*?]+)+$/;
const R_DOMAIN = /^[A-Za-z0-9*?._-]+$/; // pipestory.settings.R_DOMAIN

/** pipestory.settings._clean_domain: no scheme, no path, lower case. */
export function cleanDomain(s: string): string {
  let d = s.trim().toLowerCase().replace(/^[a-z]+:\/\//, "").split("/")[0];
  if (d.startsWith("www.") && !isPattern(d)) d = d.slice(4);
  return d;
}

export type Checked = { ok: true; value: string } | { ok: false; error: "app" | "site" };

/** A typed app: a program's file name (KeePassXC.exe; "KeePassXC" gets ".exe"), a
 *  phone app's package (com.example.app) or a pattern with * or ?. A path is cut to its
 *  file name. Commas and line breaks would split it into two entries: refused. */
export function checkApp(raw: string): Checked {
  let v = raw.trim().replace(/^"(.*)"$/, "$1").trim();
  v = v.split(/[\\/]/).pop() ?? "";
  if (!v || v.length > 260 || /[,\n\r:<>|"]/.test(v)) return { ok: false, error: "app" };
  if (isPattern(v)) return { ok: true, value: v };
  if (/\.exe$/i.test(v)) return { ok: true, value: v };
  if (R_PACKAGE.test(v)) return { ok: true, value: v };
  if (!v.includes(".") && /^[\w .()&+-]+$/.test(v)) return { ok: true, value: `${v}.exe` };
  return { ok: false, error: "app" };
}

/** A typed site, as the pipeline will save it (github.com, *.bank.example). */
export function checkSite(raw: string): Checked {
  const v = cleanDomain(raw);
  if (!v || !R_DOMAIN.test(v) || !/[.*?]/.test(v)) return { ok: false, error: "site" };
  return { ok: true, value: v };
}

export const check = (kind: PickKind, raw: string): Checked => (kind === "apps" ? checkApp(raw) : checkSite(raw));

/** Add `key` unless an entry already equals it (any case); remove it if present. */
export function toggle(list: string[], key: string): string[] {
  return list.some((x) => same(x, key)) ? list.filter((x) => !same(x, key)) : [...list, key];
}
