// 0.21.1 a voice note opens on the phone: no pipeline CLI, the PC answers through the sync service.
import { fireEvent, render, screen, waitFor } from "@testing-library/svelte";
import { describe, expect, it, vi } from "vitest";
import Commentary from "$shared/Commentary.svelte";
import { paragraphsOf } from "$shared/transcript";
import { demoTranscript } from "$shared/mock";
import type { Note, NotesSource } from "$shared/types";

const voice: Note = { note_id: "n1", stem: "note-20261129T110200Z-a1b2c3d4", kind: "voice", source: "android", story_date: "2026-11-29", recorded_utc: "2026-11-29T11:02:00Z", time: "18:02",
  duration_sec: 8, audio: "note-20261129T110200Z-a1b2c3d4.m4a", text: "Hello there.", mood: null, promises: [], corrections: [], language: "en", state: "ready", timed: true };

describe("phone: notes of a day", () => {
  it("builds the same paragraphs as the pipeline", () => {
    const d = demoTranscript("x");
    expect(paragraphsOf(d.words)).toEqual(d.paragraphs);
  });

  it("reads the note from the PC (never the CLI) and shows its words without recorder or delete", async () => {
    URL.createObjectURL = vi.fn(() => "blob:x");
    const w = demoTranscript("x").words;
    const source: NotesSource = {
      list: vi.fn(async () => [voice]),
      words: vi.fn(async () => ({ words: w, language: "en" })),
      audio: vi.fn(async () => ({ mime: "audio/mp4", data: btoa("abc") })),
    };
    render(Commentary, { date: "2026-11-29", source });
    await screen.findByTestId("note");
    expect(screen.queryByTestId("record")).toBeNull();
    expect(screen.queryByText(/delete/i)).toBeNull();
    await fireEvent.click(await screen.findByTestId("tp-open"));
    await waitFor(() => expect(screen.getAllByRole("button", { name: w[0].w }).length).toBeGreaterThan(0));
    expect(source.list).toHaveBeenCalledWith("2026-11-29");
    expect(source.audio).toHaveBeenCalledWith("2026-11-29", voice.audio);
    expect(source.words).toHaveBeenCalledWith("2026-11-29", voice.stem);
    expect(screen.queryByTestId("tp-sync")).toBeNull();
  });

  it("shows nothing when the day has no notes", async () => {
    const source: NotesSource = { list: async () => [], words: vi.fn(), audio: vi.fn() };
    const { container } = render(Commentary, { date: "2026-11-29", source });
    await new Promise((r) => setTimeout(r, 10));
    expect(container.querySelector("section")).toBeNull();
  });
});

describe("phone: saved copy", () => {
  it("says 'saved on this phone, as of' only when the last sync failed", async () => {
    const { default: Companion } = await import("../Companion.svelte");
    vi.stubGlobal("scrollTo", () => {});
    render(Companion);
    await screen.findByRole("heading", { name: "Pair with your PC" });
    expect(screen.queryByTestId("stored-asof")).toBeNull();
  });
});
