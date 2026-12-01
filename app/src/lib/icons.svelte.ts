// 0.12 real icons in every app and site list (Stats, the app drill-down, the Settings
// pickers, the cast, the Data page). The Rust side finds them on this PC (src-tauri/src/
// icons.rs: the exe's own icon, a Store app's logo, the phone's launcher icon sent over
// the paired sync, Chrome's local favicons) and caches them; nothing is fetched from the
// internet and nothing leaves the PC. Lists render at once with letter tiles; icons are
// asked in the background, a few at a time, and replace the tiles as they arrive.
import { simIcons } from "./icons-sim";

type Kind = "apps" | "names" | "sites";
const KINDS: Kind[] = ["apps", "names", "sites"];

/** Known icons: data: URIs; null = asked, none on this PC (the tile stays). */
export const icons = $state<Record<Kind, Record<string, string | null>>>({ apps: {}, names: {}, sites: {} });

const queued: Record<Kind, Set<string>> = { apps: new Set(), names: new Set(), sites: new Set() };
const asked: Record<Kind, Set<string>> = { apps: new Set(), names: new Set(), sites: new Set() };
let timer: ReturnType<typeof setTimeout> | null = null;
const BATCH = 120;

type Fetcher = (q: Record<Kind, string[]>) => Promise<Partial<Record<Kind, Record<string, string>>>>;

async function tauriFetch(q: Record<Kind, string[]>) {
  const core = await import("@tauri-apps/api/core");
  return core.invoke<Partial<Record<Kind, Record<string, string>>>>("app_icons", q);
}

let fetcher: Fetcher | null = null;
// not api.ts's inTauri: tests mock that module
const inTauri = () => typeof window !== "undefined" && "__TAURI_INTERNALS__" in window;

/** Tests plug in their own source (null: back to the default). */
export function setIconSource(f: Fetcher | null) {
  fetcher = f;
  for (const k of KINDS) {
    asked[k].clear();
    queued[k].clear();
    icons[k] = {};
  }
}

function source(): Fetcher {
  if (fetcher) return fetcher;
  return inTauri() ? tauriFetch : simIcons; // the browser demo: simulated icons
}

async function flush() {
  timer = null;
  const src = source();
  const q = { apps: [] as string[], names: [] as string[], sites: [] as string[] };
  for (const k of KINDS) {
    for (const v of queued[k]) {
      if (q[k].length >= BATCH) break;
      q[k].push(v);
      queued[k].delete(v);
    }
  }
  if (!q.apps.length && !q.names.length && !q.sites.length) return;
  let got: Partial<Record<Kind, Record<string, string>>> = {};
  try {
    got = (await src(q)) ?? {};
  } catch {
    got = {}; // no icons this time: the tiles stay
  }
  for (const k of KINDS) {
    const found = got[k] ?? {};
    const next = { ...icons[k] };
    for (const v of q[k]) next[v] = typeof found[v] === "string" && found[v].startsWith("data:image/") ? found[v] : null;
    icons[k] = next;
  }
  if (KINDS.some((k) => queued[k].size)) schedule();
}

function schedule() {
  if (!timer) timer = setTimeout(flush, 30);
}

/** Never changes state while a component renders: only queues, the answer comes later. */
function want(kind: Kind, v: string): string | null {
  if (!v) return null;
  const have = icons[kind][v];
  if (have !== undefined) return have;
  if (!asked[kind].has(v)) {
    asked[kind].add(v);
    queued[kind].add(v);
    schedule();
  }
  return null;
}

/** The icon of an app by its keys (`Code.exe`, `com.instagram.android`): the first found. */
export function appIcon(keys: string | string[] | null | undefined): string | null {
  const list = (Array.isArray(keys) ? keys : [keys]).filter((k): k is string => !!k);
  let out: string | null = null;
  for (const k of list) out ??= want("apps", k);
  return out;
}

/** An app known only by the name the story shows ("VS Code", "Instagram"). */
export const nameIcon = (name: string | null | undefined): string | null => want("names", name ?? "");

/** A site by its (scrubbed) domain; placeholders like "[ip]" never have one. */
export function siteIcon(domain: string | null | undefined): string | null {
  const d = (domain ?? "").toLowerCase().replace(/^www\./, "");
  return /^[a-z0-9.-]+\.[a-z0-9-]+$/.test(d) ? want("sites", d) : null;
}

/** A cast member: `app:code.exe`, `app:com.instagram.android`, `domain:github.com`. */
export function castIcon(castId: string): string | null {
  const i = castId.indexOf(":");
  const kind = castId.slice(0, i), ref = castId.slice(i + 1);
  if (kind === "app") return appIcon(ref);
  if (kind === "domain") return siteIcon(ref);
  return null;
}
