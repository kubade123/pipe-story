// 0.24 to-dos from notes: the Home card, "Janji kemarin" on an episode, the shared list.
import { fireEvent, render, screen, waitFor } from "@testing-library/svelte";
import { describe, expect, it, vi } from "vitest";
import { dueLabel, ordered, type Todo, type TodoActions } from "../lib/todos";
import TodoList from "../lib/TodoList.svelte";

const base = { note_id: null, quote: null, done_by: null, source: "note", suggested: null, updated_ms: 0, created_day: "2026-11-27" } as const;
const todo = (o: Partial<Todo>): Todo => ({ ...base, id: "td-a1", text: "Kirim invoice", due_day: "2026-11-28", status: "open", ...o }) as Todo;

describe("to-do helpers", () => {
  it("labels the due day", () => {
    expect(dueLabel("2026-11-28", "2026-11-28")).toBe("Due today");
    expect(dueLabel("2026-11-29", "2026-11-28")).toBe("Due tomorrow");
    expect(dueLabel("2026-11-20", "2026-11-28")).toMatch(/^Was due/);
    expect(dueLabel("2026-12-03", "2026-11-28")).toMatch(/^Due /);
  });
  it("shows open first, soonest due, and hides dropped", () => {
    const r = ordered([todo({ id: "c", status: "done" }), todo({ id: "b", due_day: "2026-11-30" }), todo({ id: "a" }), todo({ id: "d", status: "dropped" })]);
    expect(r.map((x) => x.id)).toEqual(["a", "b", "c"]);
  });
});

describe("TodoList", () => {
  const actions = (): TodoActions => ({ tick: vi.fn(), edit: vi.fn(), remove: vi.fn(), add: vi.fn() });

  it("ticks, edits, deletes and adds", async () => {
    const a = actions();
    render(TodoList, { items: [todo({ quote: "besok gua harus kirim invoice" })], actions: a });
    expect(screen.getByText("Kirim invoice")).toBeTruthy();
    expect(screen.getByText(/besok gua harus kirim invoice/)).toBeTruthy(); // the person's own words, as the source
    await fireEvent.click(screen.getByRole("checkbox"));
    expect(a.tick).toHaveBeenCalledWith("td-a1", true);
    await fireEvent.click(screen.getByLabelText("Edit"));
    await fireEvent.input(screen.getByTestId("todo-edit-input"), { target: { value: "Kirim invoice Q4" } });
    await fireEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(a.edit).toHaveBeenCalledWith("td-a1", "Kirim invoice Q4");
    await fireEvent.click(screen.getByLabelText("Delete"));
    expect(a.remove).toHaveBeenCalledWith("td-a1");
    await fireEvent.input(screen.getByTestId("todo-add-input"), { target: { value: "Beli kabel" } });
    await fireEvent.click(screen.getByTestId("todo-add"));
    expect(a.add).toHaveBeenCalledWith("Beli kabel");
  });

  it("a suggestion is only a question: confirm ticks, 'not yet' reopens", async () => {
    const a = actions();
    render(TodoList, { items: [todo({ suggested: { kind: "activity", detail: "pipe-story 42m", day: "2026-11-28" } })], actions: a });
    const box = screen.getByTestId("todo-suggested");
    expect(box.textContent).toContain("Looks done: pipe-story 42m");
    expect(screen.getByRole("checkbox").getAttribute("aria-checked")).toBe("false"); // never ticked by the app
    await fireEvent.click(screen.getByRole("button", { name: "Yes, done" }));
    expect(a.tick).toHaveBeenLastCalledWith("td-a1", true);
    await fireEvent.click(screen.getByRole("button", { name: "Not yet" }));
    expect(a.tick).toHaveBeenLastCalledWith("td-a1", false);
  });

  it("no edit / delete / add buttons when the host does not offer them (phone)", () => {
    render(TodoList, { items: [todo({})], actions: { tick: vi.fn() } });
    expect(screen.queryByLabelText("Edit")).toBeNull();
    expect(screen.queryByTestId("todo-add-input")).toBeNull();
  });

  it("says so when empty", () => {
    render(TodoList, { items: [], actions: actions() });
    expect(screen.getByTestId("todo-empty")).toBeTruthy();
  });
});

describe("Home card and Janji kemarin (browser mock)", () => {
  it("the card loads, ticks and adds through the pipeline CLI wrappers", async () => {
    const TodoCard = (await import("../lib/TodoCard.svelte")).default;
    render(TodoCard);
    await waitFor(() => expect(screen.getByTestId("todo-card")).toBeTruthy());
    await fireEvent.input(screen.getByTestId("todo-add-input"), { target: { value: "Telpon bank" } });
    await fireEvent.click(screen.getByTestId("todo-add"));
    expect(await screen.findByText("Telpon bank")).toBeTruthy();
    await fireEvent.click(screen.getAllByRole("checkbox")[0]);
    await waitFor(() => expect(screen.getAllByRole("checkbox")[0].getAttribute("aria-checked")).toBe("true"));
  });

  it("an episode with no promises from yesterday shows no section", async () => {
    const TodoYesterday = (await import("../lib/TodoYesterday.svelte")).default;
    render(TodoYesterday, { date: "2026-11-27" });
    await new Promise((r) => setTimeout(r, 20));
    expect(screen.queryByTestId("todo-yesterday")).toBeNull();
  });
});
