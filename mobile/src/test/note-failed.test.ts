// A note the PC refused shows as "could not send" with Try again / Delete (B4), and a denied
// microphone leads to the app's settings (B9). `?failed&nomic`: the stand-in starts that way.
import { fireEvent, render, screen, waitFor } from "@testing-library/svelte";
import { describe, expect, it, vi } from "vitest";
vi.hoisted(() => window.history.replaceState({}, "", "/?failed&nomic"));
import Note from "../lib/Note.svelte";
import * as phone from "../lib/phone";

describe("phone notes the PC refused, and a denied microphone", () => {
  it("a note the PC refused shows as could not send, with Try again and Delete", async () => {
    render(Note, { state: await phone.getState() });
    const row = await screen.findByTestId("failed-note");
    expect(row.textContent).toContain("Could not send");
    await fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    await waitFor(() => expect(screen.queryByTestId("failed-note")).toBeNull());
    expect((await phone.pendingNotes())[0].failed).toBe(false);
  });

  it("after the microphone was denied: a way to the app's settings", async () => {
    render(Note, { state: await phone.getState() });
    await fireEvent.click(screen.getByRole("button", { name: /Record/ }));
    expect(await screen.findByText("Microphone not allowed. You can still type a note.")).toBeTruthy();
    await fireEvent.click(screen.getByRole("button", { name: "Open app settings" }));
    expect((await phone.getState()).microphone).toBe("granted");
  });
});
