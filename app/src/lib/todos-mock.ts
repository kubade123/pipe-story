// Browser-only stand-in for `pipestory todos ...` (vite dev preview, screenshots, tests).
import type { Todo, YTodo } from "./todos";

const iso = (offset: number) => {
  const d = new Date(Date.now() + offset * 86_400_000);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
};
const base = { note_id: null, quote: null, done_by: null, source: "note" as const, suggested: null, updated_ms: 0, created_day: iso(-1) };
const configured = typeof location !== "undefined" && new URLSearchParams(location.search).has("configured");

let list: Todo[] = configured
  ? [
      { ...base, id: "td-a1", text: "Besok gua harus kirim invoice ke klien", due_day: iso(0), status: "open", quote: "besok gua harus kirim invoice ke klien" },
      { ...base, id: "td-a2", text: "Jangan lupa ngerapihin repo pipe-story", due_day: iso(0), status: "open", suggested: { kind: "activity", detail: "pipe-story 42m", day: iso(0) } },
      { ...base, id: "td-a3", text: "I need to call the bank about the card", due_day: iso(1), status: "open", quote: "I need to call the bank about the card", note_id: "n3" },
      { ...base, id: "td-a4", text: "Beli kabel HDMI", due_day: iso(1), status: "open", source: "manual" },
      { ...base, id: "td-a5", text: "Bayar listrik", due_day: iso(-1), status: "done", done_by: "you" },
    ]
  : [];
let seq = 0;

export function todosMock(args: string[]): unknown {
  const [, action] = args;
  const opt = (k: string) => { const i = args.indexOf(k); return i >= 0 ? args[i + 1] : undefined; };
  if (action === "list") return { todos: list.filter((x) => x.status !== "dropped") };
  if (action === "yesterday") {
    const todos: YTodo[] = configured && opt("--date") === "2026-11-29"
      ? [
          { ...base, id: "y1", text: "Kirim invoice ke klien", due_day: "2026-11-29", status: "done", done_by: "you", state: "done" },
          { ...base, id: "y2", text: "Ngerapihin repo pipe-story", due_day: "2026-11-29", status: "open", state: "suggested", suggested: { kind: "activity", detail: "pipe-story 42m", day: "2026-11-29" } },
          { ...base, id: "y3", text: "Bayar listrik", due_day: "2026-11-29", status: "open", state: "not_yet" },
        ]
      : [];
    return { date: opt("--date"), todos };
  }
  if (action === "add") {
    list.push({ ...base, id: `td-m${++seq}`, text: opt("--text") ?? "", due_day: iso(1), status: "open", source: "manual", created_day: iso(0) });
    return { ok: true };
  }
  const t = list.find((x) => x.id === opt("--id"));
  if (!t) return { ok: false };
  if (action === "set") {
    t.status = opt("--status") as Todo["status"];
    t.done_by = t.status === "done" ? (t.suggested ? "suggested" : "you") : null;
    t.suggested = null;
  } else if (action === "edit") t.text = opt("--text") ?? t.text;
  else if (action === "delete") t.status = "dropped";
  return { ok: true };
}
