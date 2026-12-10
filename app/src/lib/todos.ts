// To-dos from notes (0.24): the types and small helpers shared by the desktop app and the phone.
// The data is the pipeline's (pipeline/pipestory/todos.py); nothing here invents text.
import { fmtDate, t } from "./i18n.svelte";

export interface Todo {
  id: string;
  text: string;
  note_id: string | null;
  /** the person's own words in the note this to-do came from (null: added by hand) */
  quote: string | null;
  created_day: string;
  due_day: string | null;
  status: "open" | "done" | "dropped";
  /** "you" ticked it; "suggested" = ticked after "kayaknya udah" */
  done_by: "you" | "suggested" | null;
  source: "note" | "manual";
  /** open, but the evidence says it looks done: only the person confirms */
  suggested: { kind: "note" | "activity"; detail: string; day: string } | null;
  updated_ms: number;
}

export type YState = "done" | "not_yet" | "suggested";
export type YTodo = Todo & { state: YState };

/** What a card does. The desktop runs them through the pipeline; the phone queues them for the PC. */
export interface TodoActions {
  tick: (id: string, done: boolean) => Promise<void> | void;
  edit?: (id: string, text: string) => Promise<void> | void;
  remove?: (id: string) => Promise<void> | void;
  add?: (text: string) => Promise<void> | void;
}

const day = (d: Date) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
export const todayIso = () => day(new Date());

/** "Due tomorrow", "Due today", "Was due 27 Nov", "Due 3 Dec" */
export function dueLabel(due: string | null, today = todayIso()): string {
  if (!due) return "";
  const tomorrow = day(new Date(new Date(today + "T12:00:00").getTime() + 86_400_000));
  if (due === today) return t("ui.todos.due_today");
  if (due === tomorrow) return t("ui.todos.due_tomorrow");
  const date = fmtDate(due, { day: "numeric", month: "short" });
  return due < today ? t("ui.todos.overdue", { date }) : t("ui.todos.due", { date });
}

/** Open first (soonest due), then done; what the cards show. */
export function ordered(items: Todo[]): Todo[] {
  return items
    .filter((x) => x.status !== "dropped")
    .slice()
    .sort((a, b) => Number(a.status !== "open") - Number(b.status !== "open") || (a.due_day ?? "").localeCompare(b.due_day ?? "") || a.id.localeCompare(b.id));
}

/** What the suggestion chip says about why ("Kayaknya udah: …"). */
export const suggestedWhy = (s: Todo["suggested"]) => (s ? t("ui.todos.suggested_why", { why: s.detail }) : "");
