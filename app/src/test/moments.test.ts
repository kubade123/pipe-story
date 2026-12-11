import { fireEvent, render, screen, waitFor } from "@testing-library/svelte";
import { beforeEach, describe, expect, it, vi } from "vitest";

const api = vi.hoisted(() => ({ momentSet: vi.fn(), readShot: vi.fn(), readMyPhoto: vi.fn() }));
vi.mock("../lib/api", () => api);

import Moments from "../lib/Moments.svelte";
import type { Moment } from "../lib/types";

const card = { beat_id: "b1", kind: "file", source: "card", time: "16:01", big: "dedupe.py", lines: [{ label: "VS Code", icon: null, value: "45m" }], caption: "new: dedupe.py" } as const;
const M = (id: string, kind: Moment["kind"], extra: Partial<Moment> = {}): Moment => ({
  moment_id: `2026-11-29-${kind}-${id}`, story_date: "2026-11-29", kind, start: "16:01", end: "16:46", title: `T ${kind}`, caption: `C ${kind}`,
  score: 70, state: "auto", media: [{ type: "photo", photo: { ...card, lines: [...card.lines] } }], ...extra,
});

describe("Moment of the day", () => {
  beforeEach(() => Object.values(api).forEach((f) => f.mockReset()));

  it("shows kind, title, caption, pictures, the voice line; star and discard (with undo) on the PC", async () => {
    const list = [M("1601", "best"), M("1712", "funny", { media: [{ type: "voice", note_id: "n", from_sec: 0, to_sec: 6, quote: "haha it fixed itself" }] })];
    const onchange = vi.fn();
    api.momentSet.mockImplementation(async (id: string, state: string) => ({ ok: true, moments: list.filter((m) => !(m.moment_id === id && state === "discarded")) }));
    render(Moments, { moments: list, date: "2026-11-29", onchange });
    expect(screen.getByText("Moments of the day")).toBeTruthy();
    expect(screen.getAllByTestId("moment").map((e) => e.getAttribute("data-kind"))).toEqual(["best", "funny"]);
    expect(screen.getByText("Best moment")).toBeTruthy();
    expect(screen.getByText("T best")).toBeTruthy();
    expect(screen.getByText(/haha it fixed itself/)).toBeTruthy();
    expect(screen.getByText("dedupe.py")).toBeTruthy(); // the act's card drawn as the thumbnail
    await fireEvent.click(screen.getAllByRole("button", { name: "Star this moment" })[0]);
    await waitFor(() => expect(api.momentSet).toHaveBeenCalledWith("2026-11-29-best-1601", "starred"));
    await fireEvent.click(screen.getAllByRole("button", { name: "Discard" })[1]);
    await waitFor(() => expect(api.momentSet).toHaveBeenCalledWith("2026-11-29-funny-1712", "discarded"));
    expect(onchange).toHaveBeenLastCalledWith([list[0]]);
    expect(await screen.findByText(/It will not show again/)).toBeTruthy();
    await fireEvent.click(screen.getByRole("button", { name: "Undo" }));
    await waitFor(() => expect(api.momentSet).toHaveBeenLastCalledWith("2026-11-29-funny-1712", "auto"));
  });

  it("is read-only on the phone and hides discarded moments", () => {
    render(Moments, { moments: [M("1601", "best"), M("0900", "gaming", { state: "discarded" })], date: "2026-11-29", readonly: true, lang: "id" });
    expect(screen.getAllByTestId("moment")).toHaveLength(1);
    expect(screen.getByText("Momen terbaik")).toBeTruthy(); // the chip follows the story language
    expect(screen.queryByRole("button", { name: "Discard" })).toBeNull();
    expect(screen.getByText("Moment of the day")).toBeTruthy();
  });

  it("shows nothing without moments", () => {
    render(Moments, { moments: [], date: "2026-11-29" });
    expect(screen.queryByTestId("moments")).toBeNull();
  });
});
