import { fireEvent, render, screen, waitFor } from "@testing-library/svelte";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { extFor, fromBase64, mmss, newStem, toBase64, wavBytes } from "../lib/audio";

const api = vi.hoisted(() => ({
  soulList: vi.fn(async () => ({ souls: [], folder: "souls" })),
  setNativeLanguage: vi.fn(async () => {}),
  notesList: vi.fn(),
  notesAddText: vi.fn(),
  notesAddVoice: vi.fn(),
  notesDelete: vi.fn(),
  notesProcess: vi.fn(),
  readNoteAudio: vi.fn(),
  writeNoteAudio: vi.fn(),
  voiceSetup: vi.fn(),
  voiceStatus: vi.fn(),
}));
vi.mock("../lib/api", () => api);

import Commentary from "../lib/Commentary.svelte";

const note = (o: Record<string, unknown> = {}) => ({
  note_id: "n1", kind: "text", source: "windows", story_date: "2026-11-27", recorded_utc: "2026-11-27T12:00:00Z", time: "19:00",
  duration_sec: null, audio: null, text: "Tired but proud. Tomorrow I will write the docs.", mood: "mixed",
  promises: ["Tomorrow I will write the docs."], corrections: [], language: "en", state: "ready", ...o,
});

describe("audio helpers", () => {
  it("writes a 16-bit mono WAV header", () => {
    const b = wavBytes(new Float32Array([0, 1, -1]), 16000);
    const v = new DataView(b.buffer);
    expect(String.fromCharCode(...b.slice(0, 4))).toBe("RIFF");
    expect(v.getUint32(24, true)).toBe(16000);
    expect(v.getUint16(22, true)).toBe(1);
    expect(v.getInt16(46, true)).toBe(32767);
    expect(v.getInt16(48, true)).toBe(-32768);
  });
  it("names notes the way the pipeline expects", () => {
    expect(newStem(new Date("2026-11-28T01:30:45.123Z"))).toMatch(/^note-20261128T013045Z-[0-9a-f]{8}$/);
    expect(extFor("audio/ogg;codecs=opus")).toBe("ogg");
    expect(extFor("audio/webm;codecs=opus")).toBe("webm");
    expect(mmss(605)).toBe("10:05");
    expect([...fromBase64(toBase64(new Uint8Array([0, 255, 7])))]).toEqual([0, 255, 7]);
  });
});

describe("Director's commentary", () => {
  beforeEach(() => Object.values(api).forEach((f) => f.mockReset()));

  it("shows notes with mood and promises, writes a text note and deletes after a second click", async () => {
    api.notesList.mockResolvedValueOnce({ date: "2026-11-27", notes: [] }).mockResolvedValue({ date: "2026-11-27", notes: [note()] });
    api.notesAddText.mockResolvedValue({ ok: true, note_id: "n1" });
    api.notesProcess.mockResolvedValue({ notes: 1, transcribed: 0, insights: 1, needs_conversion: [], needs_model: false, errors: [] });
    api.notesDelete.mockResolvedValue({ ok: true });
    render(Commentary, { date: "2026-11-27" });
    await fireEvent.click(await screen.findByRole("button", { name: /Write a note/ }));
    await fireEvent.input(screen.getByLabelText("Your note"), { target: { value: "Tired but proud. Tomorrow I will write the docs." } });
    await fireEvent.click(screen.getByRole("button", { name: "Save note" }));
    expect(api.notesAddText).toHaveBeenCalledWith("2026-11-27", "Tired but proud. Tomorrow I will write the docs.");
    expect(await screen.findByText("mixed")).toBeTruthy();
    expect(screen.getByText(/Promised:/).closest("p")?.textContent).toContain("write the docs");
    await fireEvent.click(screen.getByRole("button", { name: "Delete" }));
    expect(api.notesDelete).not.toHaveBeenCalled();
    await fireEvent.click(screen.getByRole("button", { name: "Delete for good?" }));
    expect(api.notesDelete).toHaveBeenCalledWith("n1");
  });

  it("offers the speech model download with its size and progress", async () => {
    api.notesList.mockResolvedValue({ date: "2026-11-27", notes: [note({ kind: "voice", text: null, mood: null, promises: [], state: "processing", audio: "note-20261127T120000Z-aaaaaaaa.webm" })] });
    api.notesProcess.mockResolvedValueOnce({ notes: 1, transcribed: 0, insights: 0, needs_conversion: [], needs_model: true, errors: [] })
      .mockResolvedValue({ notes: 1, transcribed: 1, insights: 1, needs_conversion: [], needs_model: false, errors: [] });
    api.voiceStatus.mockResolvedValue({ ready: false, model: "small", model_label: "small (488 MB, recommended)", download_mb: 497, models: {}, installed_models: [] });
    api.voiceSetup.mockImplementation(async (_m: string, on: (e: Record<string, unknown>) => void) => {
      on({ what: "speech model", pct: 50, done_mb: 244, total_mb: 488 });
      return { ready: true, model: "small", model_label: "", download_mb: 0, models: {}, installed_models: ["small"] };
    });
    // a voice note without a WAV is "processing": ask the pipeline once by hand
    const { component } = render(Commentary, { date: "2026-11-27" });
    expect(component).toBeTruthy();
    expect(await screen.findByText(/Not transcribed yet/)).toBeTruthy();
    await fireEvent.click(screen.getByRole("button", { name: /Write a note/ }));
    api.notesAddText.mockResolvedValue({ ok: true });
    await fireEvent.input(screen.getByLabelText("Your note"), { target: { value: "x" } });
    await fireEvent.click(screen.getByRole("button", { name: "Save note" }));
    const dl = await screen.findByRole("button", { name: "Download the speech model (497 MB)" });
    expect(screen.getByTestId("need-model").textContent).toContain("small (488 MB, recommended)");
    await fireEvent.click(dl);
    await waitFor(() => expect(api.voiceSetup).toHaveBeenCalledWith("small", expect.any(Function)));
    await waitFor(() => expect(screen.queryByTestId("need-model")).toBeNull());
    expect(api.notesProcess).toHaveBeenCalledTimes(2);
  });

  it("explains a missing microphone", async () => {
    api.notesList.mockResolvedValue({ date: "2026-11-27", notes: [] });
    Object.defineProperty(navigator, "mediaDevices", { value: { getUserMedia: () => Promise.reject(new Error("Permission denied")) }, configurable: true });
    render(Commentary, { date: "2026-11-27" });
    await fireEvent.click(await screen.findByRole("button", { name: /Record a voice note/ }));
    expect((await screen.findByRole("alert")).textContent).toContain("Permission denied");
  });
});
