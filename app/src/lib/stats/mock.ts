// Browser-only stand-in for `pipestory stats` (vite dev, screenshots, tests): demo answers
// made from simulated days by tools/stats_demo.py (public/demo/stats/). The demo "today"
// is 2026-11-29; days, weeks and months without a demo file answer the empty page.
import { i18n } from "../i18n.svelte";

const TODAY = "2026-11-29";
const FILES: Record<string, string[]> = { day: ["2026-11-27", "2026-11-28", "2026-11-29"], week: ["2026-11-29"], month: ["2026-11-29"] };

function bounds(kind: string, d: string): [string, string] {
  const x = new Date(`${d}T12:00:00Z`);
  const iso = (v: Date) => v.toISOString().slice(0, 10);
  if (kind === "week") {
    const a = new Date(x);
    a.setUTCDate(x.getUTCDate() - ((x.getUTCDay() + 6) % 7));
    const b = new Date(a);
    b.setUTCDate(a.getUTCDate() + 6);
    return [iso(a), iso(b)];
  }
  if (kind === "month") return [`${d.slice(0, 7)}-01`, iso(new Date(Date.UTC(x.getUTCFullYear(), x.getUTCMonth() + 1, 0, 12)))];
  return [d, d];
}

function shift(kind: string, d: string, step: number): string {
  const x = new Date(`${bounds(kind, d)[0]}T12:00:00Z`);
  if (kind === "day") x.setUTCDate(x.getUTCDate() + step);
  else if (kind === "week") x.setUTCDate(x.getUTCDate() + 7 * step);
  else x.setUTCMonth(x.getUTCMonth() + step);
  return x.toISOString().slice(0, 10);
}

async function json(path: string): Promise<Record<string, any> | null> {
  const r = await fetch(path).catch(() => null);
  return r && r.ok ? r.json() : null;
}

export async function statsMock<T>(args: string[]): Promise<{ code: number; data: T }> {
  const get = (k: string) => { const i = args.indexOf(k); return i > 0 ? args[i + 1] : ""; };
  const lang = i18n.lang === "id" ? "id" : "en";
  let date = get("--date") || "today";
  if (date === "today") date = TODAY;
  if (date === "yesterday") date = shift("day", TODAY, -1);
  if (args[1] === "app") {
    const slug = get("--name").toLowerCase().replace(/[^\p{L}\p{N}]/gu, "-");
    const doc = (await json(`demo/stats/app.${slug}.${lang}.json`)) ?? (await json(`demo/stats/app.vs-code.${lang}.json`));
    return { code: 0, data: doc as T };
  }
  const kind = get("--period") || "day";
  const [a, b] = bounds(kind, date);
  const file = FILES[kind]?.find((f) => a <= f && f <= b);
  let doc = file ? await json(`demo/stats/${kind}.${file}.${lang}.json`) : null;
  if (!doc) {
    doc = await json(`demo/stats/empty.${kind}.${lang}.json`);
    if (doc) {
      const next = shift(kind, date, 1);
      doc.period = { ...doc.period, date, from: a, to: b, prev: shift(kind, date, -1), next: next <= TODAY ? next : null, today: TODAY };
      doc.episode = null;
    }
  } else {
    doc.period = { ...doc.period, date: kind === "day" ? date : doc.period.date };
  }
  return { code: 0, data: doc as T };
}
