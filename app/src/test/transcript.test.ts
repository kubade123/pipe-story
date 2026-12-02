import { fireEvent, render, screen, waitFor } from "@testing-library/svelte";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { activeWord, seekTime, wordIndexAt } from "../lib/transcript";
import type { Note, NoteTranscript } from "../lib/types";

const api = vi.hoisted(() => ({
  notesTranscript: vi.fn(),
  notesRetime: vi.fn(),
  readNoteAudio: vi.fn(),
  writeNoteAudio: vi.fn(),
}));
vi.mock("../lib/api", () => api);
vi.mock("../lib/audio", async (orig) => ({ ...(await orig<typeof import("../lib/audio")>()), toWav16k: vi.fn(async () => new Uint8Array([1])) }));

import TranscriptPlayer from "../lib/TranscriptPlayer.svelte";

const W = (w: string, start: number, end: number) => ({ w, start, end });
const words = [W("Halo", 0, 0.4), W("semua,", 0.5, 1.0), W("hari", 1.1, 1.4), W("ini", 1.5, 1.8), W("capek.", 1.9, 2.4), W("Besok", 6, 6.5), W("libur.", 6.6, 7)];

describe("word alignment", () => {
  it("finds the word being spoken (binary search)", () => {
    expect(wordIndexAt(words, -1)).toBe(-1);
    expect(wordIndexAt(words, 0)).toBe(0);
    expect(wordIndexAt(words, 0.45)).toBe(0);
    expect(wordIndexAt(words, 1.1)).toBe(2);
    expect(wordIndexAt(words, 99)).toBe(6);
    expect(wordIndexAt([], 3)).toBe(-1);
  });
  it("lights nothing after a long silence, and seeks a hair early", () => {
    expect(activeWord(words, 2.0)).toBe(4);
    expect(activeWord(words, 5.5)).toBe(-1);
    expect(activeWord(words, 6.2)).toBe(5);
    expect(seekTime(words[0])).toBe(0);
    expect(seekTime(words[2])).toBeCloseTo(1.05);
  });
});

const note = (o: Partial<Note> = {}): Note => ({
  note_id: "n1", kind: "voice", source: "windows", story_date: "2026-11-27", recorded_utc: "2026-11-27T12:00:00Z", time: "19:00", duration_sec: 8,
  audio: "note-x.webm", text: "Halo semua, hari ini capek. Besok libur.", mood: "neutral", promises: [], corrections: [], language: "id", state: "ready", timed: true, ...o,
});
const tr = (): NoteTranscript => ({
  note_id: "n1", words, text: "", language: "id", duration_sec: 8,
  paragraphs: [{ start: 0, end: 2.4, first: 0, last: 4 }, { start: 6, end: 7, first: 5, last: 6 }],
});

describe("TranscriptPlayer", () => {
  beforeEach(() => {
    Object.values(api).forEach((f) => f.mockReset());
    api.readNoteAudio.mockResolvedValue({ mime: "audio/webm", data: "AAAA" });
    URL.createObjectURL = vi.fn(() => "blob:x");
    URL.revokeObjectURL = vi.fn();
    HTMLMediaElement.prototype.play = vi.fn(async () => {});
  });

  it("shows paragraphs with times, highlights the spoken word and seeks on click", async () => {
    api.notesTranscript.mockResolvedValue(tr());
    const { container } = render(TranscriptPlayer, { date: "2026-11-27", note: note() });
    await fireEvent.click(screen.getByTestId("tp-open"));
    const times = await screen.findAllByTestId("tp-time");
    expect(times.map((b) => b.textContent)).toEqual(["0:00", "0:06"]);
    const audio = container.querySelector("audio")!;
    audio.currentTime = 1.2;
    await fireEvent(audio, new Event("seeked"));
    expect(screen.getByRole("button", { name: "hari" }).getAttribute("aria-current")).toBe("true");
    expect(screen.getByRole("button", { name: "Halo" }).getAttribute("aria-current")).toBeNull();
    await fireEvent.click(screen.getByRole("button", { name: "Besok" }));
    expect(audio.currentTime).toBeCloseTo(5.95);
    expect(HTMLMediaElement.prototype.play).toHaveBeenCalled();
    await fireEvent.click(times[1]);
    expect(audio.currentTime).toBe(6);
  });

  it("moves between words with the arrow keys", async () => {
    api.notesTranscript.mockResolvedValue(tr());
    render(TranscriptPlayer, { date: "2026-11-27", note: note() });
    await fireEvent.click(screen.getByTestId("tp-open"));
    const first = await screen.findByRole("button", { name: "Halo" });
    first.focus();
    await fireEvent.keyDown(first, { key: "ArrowRight" });
    expect(document.activeElement?.textContent).toBe("semua,");
    await fireEvent.keyDown(document.activeElement!, { key: "End" });
    expect(document.activeElement?.textContent).toBe("libur.");
  });

  it("an older note without timing offers to sync, then shows the words", async () => {
    api.notesRetime.mockResolvedValue({ errors: [] });
    api.notesTranscript.mockResolvedValue(tr());
    render(TranscriptPlayer, { date: "2026-11-27", note: note({ timed: false }) });
    await fireEvent.click(screen.getByTestId("tp-open"));
    await fireEvent.click(await screen.findByTestId("tp-sync"));
    await waitFor(() => expect(api.notesRetime).toHaveBeenCalledWith("2026-11-27", "n1", expect.any(Function)));
    expect(await screen.findByRole("button", { name: "capek." })).toBeTruthy();
    expect(api.writeNoteAudio).toHaveBeenCalledWith("2026-11-27", "note-x", "16k.wav", expect.any(String));
  });
});
