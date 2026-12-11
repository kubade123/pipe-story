// Voice notes keep recording when you leave the Note screen (B1) and the note day is a
// real date (B5/U5/U6). The in-browser stand-in plays the phone.
import { fireEvent, render, screen } from "@testing-library/svelte";
import { describe, expect, it, vi } from "vitest";
import Companion from "../Companion.svelte";
import Note from "../lib/Note.svelte";
import * as phone from "../lib/phone";

describe("phone voice notes", () => {
  it("leaving the Note tab keeps the recording; the pill leads back; Stop saves it", async () => {
    vi.stubGlobal("scrollTo", () => {});
    await phone.pair("pipestory-pair:v1?h=192.168.1.20&p=47823");
    render(Companion);
    await fireEvent.click(await screen.findByRole("button", { name: "Note" }));
    await fireEvent.click(await screen.findByRole("button", { name: /Record/ }));
    expect(await screen.findByTestId("recording")).toBeTruthy();
    await fireEvent.click(screen.getByRole("button", { name: "Home" }));
    // still recording on the phone, and the tab bar says so
    const pill = await screen.findByTestId("rec-pill");
    expect(pill.textContent).toContain("Recording");
    expect((await phone.getState()).recording).toBe(true);
    expect((await phone.pendingNotes()).length).toBe(0);
    await fireEvent.click(pill);
    expect(await screen.findByTestId("recording")).toBeTruthy();
    expect(screen.queryByTestId("rec-pill")).toBeNull();
    await fireEvent.click(screen.getByRole("button", { name: "Stop" }));
    expect((await screen.findByTestId("saved-voice")).textContent).toContain("waiting for PC");
    const notes = await phone.pendingNotes();
    expect(notes.length).toBe(1);
    expect(notes[0].kind).toBe("voice");
  });

  it("the day is a real date with Today / Yesterday, never after today", async () => {
    const st = { ...(await phone.getState()), day_start: "05:30" };
    render(Note, { state: st });
    const input = screen.getByLabelText("Which day is this about?") as HTMLInputElement;
    const today = phone.defaultNoteDay(new Date(), "05:30");
    expect(input.type).toBe("date");
    expect(input.value).toBe(today);
    expect(input.max).toBe(phone.localDate(new Date()));
    await fireEvent.click(screen.getByRole("button", { name: "Yesterday" }));
    expect(input.value).toBe(phone.dayBefore(today));
    await fireEvent.click(screen.getByRole("button", { name: "Today" }));
    expect(input.value).toBe(today);
    // the PC's day start decides the default day: 05:00 on the 28th is still the 27th
    expect(phone.defaultNoteDay(new Date(2026, 10, 28, 5, 0), "05:30")).toBe("2026-11-27");
    expect(phone.defaultNoteDay(new Date(2026, 10, 28, 5, 0))).toBe("2026-11-28");
    expect(phone.validDay("2026-13-45") || phone.validDay("2026-02-30")).toBe(false);
    expect(phone.validDay("2028-02-29") && phone.dayBefore("2026-03-01") === "2026-02-28").toBe(true);
  });
});
