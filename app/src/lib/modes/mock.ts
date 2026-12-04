// Browser-only stand-in for the mode commands (vite dev, screenshots, tests):
// demo pages from public/demo/modes/, decisions and answers kept in memory.
import type { ModePage, PortfolioPage, LearnerPage, ReviewCard, Rollup } from "./types";

const decisions = new Map<string, { status: "confirmed" | "rejected"; title?: string; summary?: string; skills?: string[] }>();
const answers = new Map<string, string>();
const pages = new Map<string, ModePage>();

async function load(date: string, mode: string): Promise<ModePage | null> {
  const k = `${date}.${mode}`;
  if (pages.has(k)) return structuredClone(pages.get(k)!);
  const r = await fetch(`demo/modes/${k}.json`).catch(() => null);
  if (!r || !r.ok) return null;
  const doc = (await r.json()) as ModePage;
  pages.set(k, doc);
  return structuredClone(doc);
}

function overlay(doc: ModePage): ModePage {
  if (doc.mode === "portfolio") {
    const p = doc as PortfolioPage;
    for (const e of p.entries) {
      const d = decisions.get(e.candidate_id);
      e.status = d?.status ?? "pending";
      if (d?.status === "confirmed") e.confirmed = { title: d.title ?? e.title, summary: d.summary ?? e.summary, skills: d.skills ?? e.skills, edited: !!d.title, decided_at: "" };
      else delete e.confirmed;
    }
    p.counts = { pending: 0, confirmed: 0, rejected: 0 };
    for (const e of p.entries) p.counts[e.status] += 1;
  }
  if (doc.mode === "learner") {
    const l = doc as LearnerPage;
    if (l.review) {
      const all = [...l.review.due, ...l.review.answered];
      l.review.due = all.filter((c) => !answers.has(c.card_id));
      l.review.answered = all.filter((c) => answers.has(c.card_id)).map((c) => ({ ...c, result: answers.get(c.card_id) }) as ReviewCard);
    }
  }
  return doc;
}

const arg = (args: string[], k: string) => { const i = args.indexOf(k); return i >= 0 ? args[i + 1] : ""; };

export async function modesMock<T>(args: string[], stdin?: string): Promise<{ code: number; data: T }> {
  const [cmd, sub] = args;
  let data: unknown;
  if (cmd === "mode" && sub === "list") {
    const date = arg(args, "--date");
    const have = [];
    for (const m of ["data", "portfolio", "learner", "balance"]) if (await load(date, m)) have.push(m);
    data = { date, modes: ["story", ...have] };
  } else if (cmd === "mode") {
    const doc = await load(arg(args, "--date"), arg(args, "--mode"));
    data = doc ? { ...overlay(doc), action: sub === "regenerate" ? "generated" : "cached" } : sub === "peek" ? null : { ok: false, message: "no demo page for this day" };
  } else if (cmd === "portfolio" && sub === "decide") {
    const id = arg(args, "--id"), d = arg(args, "--decision");
    const edits = stdin ? JSON.parse(stdin) : {};
    if (d === "undo") decisions.delete(id);
    else decisions.set(id, { status: d === "reject" ? "rejected" : "confirmed", ...edits });
    data = { ok: true, entry: { entry_id: id, status: d === "undo" ? "pending" : decisions.get(id)?.status }, confirmed_total: [...decisions.values()].filter((x) => x.status === "confirmed").length };
  } else if (cmd === "portfolio" && sub === "rollup") {
    const kind = args.includes("--week") ? "week" : "month";
    const conf = [...decisions.entries()].filter(([, v]) => v.status === "confirmed");
    const r: Rollup = {
      kind, key: arg(args, `--${kind}`), label: kind === "week" ? "Week of 23 November 2026" : "November 2026", from: "", to: "", count: conf.length,
      bullets: conf.map(([, v]) => v.title ?? "Confirmed work"), writer: "template", validation_status: "template", entries: [],
      linkedin: conf.length ? "This week I shipped a fix I had been chasing for days and learned how QUALIFY filters window results. #learning #building" : "",
    };
    data = r;
  } else if (cmd === "learner" && sub === "answer") {
    answers.set(arg(args, "--card"), arg(args, "--result"));
    data = { ok: true, card: { card_id: arg(args, "--card"), box: arg(args, "--result") === "remembered" ? 1 : 0 } };
  } else data = { ok: true, due: [] };
  return { code: 0, data: data as T };
}
