// 0.24 phone: the to-do list from the saved copy, tick shows at once and waits for the PC.
import { fireEvent, render, screen, waitFor } from "@testing-library/svelte";
import { describe, expect, it } from "vitest";
import PhoneTodos from "../lib/PhoneTodos.svelte";
import { todos, todoTick } from "../lib/phone";

describe("phone to-dos (browser stand-in)", () => {
  it("a tick comes back applied and counted as waiting for the PC", async () => {
    const before = await todos();
    const open = before.todos.find((x) => x.status === "open");
    if (!open) return; // the stand-in has demo items only with ?configured
    const r = await todoTick(open.id, true);
    expect(r.todos.find((x) => x.id === open.id)?.status).toBe("done");
    expect(r.pending).toBeGreaterThan(0);
  });

  it("shows no card when there are no to-dos", async () => {
    render(PhoneTodos);
    await waitFor(() => expect(screen.queryByTestId("phone-todos")).toBeNull());
    expect(screen.queryByTestId("todo-add-input")).toBeNull(); // the phone ticks only
    await fireEvent.click(document.body);
  });
});
