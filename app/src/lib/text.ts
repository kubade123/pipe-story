// Pure helpers shared by the components (unit-tested).
import { fmtDate, t } from "./i18n.svelte";

export interface Piece {
  text: string;
  mark: boolean;
}

/** Split a paragraph into plain and highlighted pieces. Highlights are matched
 * literally (first occurrence each); no HTML is ever injected. */
export function markPieces(text: string, highlights: string[]): Piece[] {
  const ranges: [number, number][] = [];
  for (const h of [...new Set(highlights)].filter(Boolean).sort((a, b) => b.length - a.length)) {
    const i = text.indexOf(h);
    if (i < 0) continue;
    const j = i + h.length;
    if (ranges.some(([a, b]) => i < b && j > a)) continue;
    ranges.push([i, j]);
  }
  ranges.sort((a, b) => a[0] - b[0]);
  const out: Piece[] = [];
  let pos = 0;
  for (const [a, b] of ranges) {
    if (a > pos) out.push({ text: text.slice(pos, a), mark: false });
    out.push({ text: text.slice(a, b), mark: true });
    pos = b;
  }
  if (pos < text.length) out.push({ text: text.slice(pos), mark: false });
  return out;
}

/** "The villain" in `lang` (the episode's own language). */
export function roleLabel(role: string, lang?: string | null): string {
  const k = `story.roles.${role}`;
  const v = t(k, undefined, lang);
  return v === k ? role : v;
}

const PALETTE = ["--a-1", "--a-2", "--a-3", "--a-4", "--a-5", "--a-6", "--a-7", "--a-8"];

const KNOWN: Record<string, string> = {
  "code.exe": "--a-1", "cursor.exe": "--a-1", "chrome.exe": "--a-2", "msedge.exe": "--a-2", "firefox.exe": "--a-7",
  "windowsterminal.exe": "--a-4", "powershell.exe": "--a-4", "pwsh.exe": "--a-4", "cmd.exe": "--a-4",
  "dbeaver.exe": "--a-5", "datagrip64.exe": "--a-5", "slack.exe": "--a-6", "ms-teams.exe": "--a-8", "zoom.exe": "--a-8",
};

/** Stable color token for an app key (mockup colors for common apps). */
export function appColor(app: string | null): string {
  if (!app) return "var(--a-idle)";
  const k = KNOWN[app.toLowerCase()];
  if (k) return `var(${k})`;
  let h = 0;
  for (const c of app.toLowerCase()) h = (h * 31 + c.charCodeAt(0)) >>> 0;
  return `var(${PALETTE[h % PALETTE.length]})`;
}

/** Two letters for an app or site without an icon: "VS Code" -> "VS", "reddit.com" -> "RE". */
export function monogram(name: string): string {
  const clean = name.replace(/\.exe$/i, "").replace(/^www\./, "").replace(/\..*$/, (m) => (name.includes(" ") ? m : ""));
  const words = clean.split(/[\s_-]+/).filter(Boolean);
  const m = words.length > 1 ? words[0][0] + words[1][0] : clean.slice(0, 2);
  return m.toUpperCase();
}

export function appLabel(app: string | null): string {
  if (!app) return t("ui.strip.locked");
  return app.replace(/\.exe$/i, "");
}

/** "Fri 27 Nov" / "Jum, 27 Nov" in the app language. */
export function shortDate(iso: string, lang?: string | null): string {
  return fmtDate(iso, { weekday: "short", day: "numeric", month: "short" }, lang);
}
