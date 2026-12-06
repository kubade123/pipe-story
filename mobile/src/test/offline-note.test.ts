// Recording works with no PC: saved on the phone at once, shown as waiting, dropped only by the owner.
import { fireEvent, render, screen } from "@testing-library/svelte";
import { describe, expect, it } from "vitest";
import Note from "../lib/Note.svelte";
import { getState } from "../lib/phone";

describe("phone Note offline", () => {
  it("a text note shows as saved on the phone, waiting for the PC", async () => {
    const onstate = () => {};
    render(Note, { state: await getState(), onstate, forDay: "2026-11-29" });
    await fireEvent.input(screen.getByLabelText("What should the story know?"), { target: { value: "lunch with the team" } });
    await fireEvent.click(screen.getByRole("button", { name: "Save text note" }));
    const list = await screen.findByTestId("pending");
    expect(list.textContent).toContain("lunch with the team");
    expect(list.textContent).toContain("Saved on phone · waiting for PC");
  });

  it("a voice note is saved when recording stops, and can be discarded", async () => {
    render(Note, { state: await getState(), onstate: () => {}, forDay: "2026-11-29" });
    await fireEvent.click(screen.getByRole("button", { name: /Record/ }));
    await fireEvent.click(await screen.findByRole("button", { name: "Stop" }));
    expect((await screen.findByTestId("saved-voice")).textContent).toContain("waiting for PC");
    await fireEvent.click(screen.getByRole("button", { name: "Discard" }));
    await screen.findByRole("button", { name: /Record/ });
  });
});
