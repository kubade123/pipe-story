import { fireEvent, render, screen, waitFor } from "@testing-library/svelte";
import { describe, expect, it, vi } from "vitest";

const api = vi.hoisted(() => ({ readShot: vi.fn(), readMyPhoto: vi.fn() }));
vi.mock("../lib/api", () => api);

import Lightbox from "../lib/Lightbox.svelte";
import Polaroid from "../lib/Polaroid.svelte";
import { pictureFiles, placeByTime, toPhoto } from "../lib/photos";

describe("screenshot polaroid (M5)", () => {
  it("shows the screenshot, and Remove photo needs a second click", async () => {
    api.readShot.mockResolvedValue("data:image/jpeg;base64,/9j/4AAQ");
    const onremove = vi.fn();
    const photo = { beat_id: "b", kind: "shot", source: "shot", time: "09:10", big: "", lines: [], caption: "the query that started it",
      image: "shots/shot-20261127T021000Z-0000abcd.jpg", shot_id: "win-x-20261127T021000Z-0000abcd" } as const;
    const { container } = render(Polaroid, { photo: { ...photo, lines: [] }, date: "2026-11-27", onremove });
    await waitFor(() => expect(container.querySelector("img.shot")?.getAttribute("src")).toMatch(/^data:image\/jpeg/));
    expect(api.readShot).toHaveBeenCalledWith("2026-11-27", photo.image);
    expect(container.querySelector("figcaption")?.textContent).toBe("the query that started it");
    await fireEvent.click(screen.getByRole("button", { name: "Remove photo" }));
    expect(onremove).not.toHaveBeenCalled();
    await fireEvent.click(screen.getByRole("button", { name: "Remove for good?" }));
    expect(onremove).toHaveBeenCalledWith(photo.shot_id);
  });

  it("generated cards have no Remove button", () => {
    render(Polaroid, { photo: { beat_id: "b", kind: "focus", source: "card", time: "", big: "1h", lines: [], caption: "c" }, date: "d", onremove: () => {} });
    expect(screen.queryByRole("button", { name: /remove/i })).toBeNull();
  });

  it("a click on any photo opens the viewer", async () => {
    const onopen = vi.fn();
    render(Polaroid, { photo: { beat_id: "b", kind: "focus", source: "card", time: "", big: "1h", lines: [], caption: "the long stretch" }, date: "d", onopen });
    await fireEvent.click(screen.getByRole("button", { name: "Open photo: the long stretch" }));
    expect(onopen).toHaveBeenCalledOnce();
  });
});

describe("the owner's pictures (0.13)", () => {
  const beats = [
    { beat_id: "setup", start: "09:05", end: "10:40" },
    { beat_id: "spiral", start: "11:10", end: "11:50" },
    { beat_id: "late", start: "23:10", end: "01:30" },
  ];

  it("sit next to the act of the time they were taken (same rules as the pipeline)", () => {
    expect(placeByTime("09:30", beats)).toBe("setup");
    expect(placeByTime("10:55", beats)).toBe("setup");
    expect(placeByTime("11:00", beats)).toBe("spiral");
    expect(placeByTime("00:20", beats)).toBe("late");
    expect(placeByTime("04:10", beats)).toBe("setup");
    expect(placeByTime(null, beats)).toBe("setup");
    expect(placeByTime("12:00", [])).toBeNull();
  });

  it("keep the owner's act while it exists", () => {
    const p = { photo_id: "mine-0123456789ab", file: "mine-0123456789ab.jpg", source: "file", taken_local: "2026-11-27T09:30", taken_from: "exif",
      beat_id: "late", placed_by: "owner", caption: "", width: 10, height: 10, animated: false } as const;
    expect(toPhoto(p, beats).beat_id).toBe("late");
    expect(toPhoto({ ...p, beat_id: "gone" }, beats).beat_id).toBe("setup");
  });

  it("only pictures and GIFs are taken from a drop or paste", () => {
    const f = (name: string, type: string) => new File(["x"], name, { type });
    const r = pictureFiles([f("a.png", "image/png"), f("b.gif", "image/gif"), f("c.mp4", "video/mp4"), f("d.txt", "text/plain")]);
    expect(r.pictures.map((x) => x.name)).toEqual(["a.png", "b.gif"]);
    expect(r.other).toBe(2);
  });

  it("caption, move and remove", async () => {
    api.readMyPhoto.mockResolvedValue("data:image/png;base64,iVBORw0KGgo=");
    const oncaption = vi.fn();
    const onmove = vi.fn();
    const ondelete = vi.fn();
    const photo = { beat_id: "setup", kind: "mine", source: "mine", time: "09:30", big: "", lines: [], caption: "", image: "mine-0123456789ab.png", photo_id: "mine-0123456789ab" } as const;
    const acts = beats.map((b) => ({ beat_id: b.beat_id, label: `${b.start} · ${b.beat_id}` }));
    const { container } = render(Polaroid, { photo: { ...photo, lines: [] }, date: "2026-11-27", acts, oncaption, onmove, ondelete, onopen: () => {} });
    await waitFor(() => expect(container.querySelector("img.shot")?.getAttribute("src")).toMatch(/^data:image\/png/));
    expect(api.readMyPhoto).toHaveBeenCalledWith("2026-11-27", photo.image);
    expect(container.querySelector("figcaption")?.textContent).toBe("Your picture · 09:30");
    await fireEvent.click(screen.getByRole("button", { name: "Add caption" }));
    await fireEvent.input(screen.getByRole("textbox", { name: "Caption" }), { target: { value: "Boss fight, round three" } });
    await fireEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(oncaption).toHaveBeenCalledWith(photo.photo_id, "Boss fight, round three");
    await fireEvent.change(screen.getByRole("combobox", { name: "Move next to another act" }), { target: { value: "late" } });
    expect(onmove).toHaveBeenCalledWith(photo.photo_id, "late");
    await fireEvent.click(screen.getByRole("button", { name: "Remove photo" }));
    await fireEvent.click(screen.getByRole("button", { name: "Remove for good?" }));
    expect(ondelete).toHaveBeenCalledWith(photo.photo_id);
  });
});

describe("the photo viewer (0.13)", () => {
  const card = (caption: string) => ({ beat_id: caption, kind: "focus", source: "card", time: "10:00", big: "1h", lines: [], caption }) as const;

  it("shows the caption, goes to the next / previous photo, zooms and closes with Esc", async () => {
    const onclose = vi.fn();
    const photos = [card("first"), card("second"), card("third")].map((p) => ({ ...p, lines: [] }));
    render(Lightbox, { photos, index: 0, date: "2026-11-27", onclose });
    const dialog = screen.getByRole("dialog", { name: "Photo viewer" });
    expect(document.querySelector(".cap")?.textContent).toContain("first");
    expect(screen.getByText("1 of 3")).toBeTruthy();
    await fireEvent.keyDown(dialog, { key: "ArrowRight" });
    expect(document.querySelector(".cap")?.textContent).toContain("second");
    await fireEvent.click(screen.getByRole("button", { name: "Previous photo" }));
    await fireEvent.click(screen.getByRole("button", { name: "Previous photo" }));
    expect(document.querySelector(".cap")?.textContent).toContain("third");
    await fireEvent.click(screen.getByRole("button", { name: "Zoom in" }));
    expect((document.querySelector(".frame") as HTMLElement).style.transform).toContain("scale(1.5)");
    await fireEvent.keyDown(dialog, { key: "0" });
    expect((document.querySelector(".frame") as HTMLElement).style.transform).toContain("scale(1)");
    await fireEvent.keyDown(dialog, { key: "Escape" });
    expect(onclose).toHaveBeenCalledOnce();
  });
});

describe("photo loading state and retry (0.16.1)", () => {
  it("says it is loading, then offers Try again when the picture fails, and shows it after a retry", async () => {
    api.readShot.mockReset();
    api.readShot.mockRejectedValueOnce(new Error("offline")).mockResolvedValue("data:image/jpeg;base64,/9j/4AAQ");
    const photo = { beat_id: "b", kind: "shot", source: "shot", time: "09:10", big: "", lines: [], caption: "c",
      image: "shots/shot-20261127T031000Z-0000beef.jpg", shot_id: "s" } as const;
    const { container } = render(Polaroid, { photo: { ...photo, lines: [] }, date: "2026-11-27" });
    expect(container.querySelector('[data-testid="photo-loading"]')).not.toBeNull();
    const retry = await screen.findByRole("button", { name: "Try again" });
    expect(container.querySelector('[data-testid="photo-failed"]')).not.toBeNull();
    await fireEvent.click(retry);
    await waitFor(() => expect(container.querySelector("img.shot")).not.toBeNull());
    expect(screen.queryByRole("button", { name: "Try again" })).toBeNull();
  });

  it("the phone loader serves pictures instead of the PC app's commands", async () => {
    const { setPhotoLoader, photoSrc } = await import("../lib/photos");
    const load = vi.fn().mockResolvedValue("data:image/png;base64,AA");
    setPhotoLoader(load);
    await photoSrc("2026-11-27", { kind: "mine", image: "mine-0123456789ab.png" } as never);
    await photoSrc("2026-11-27", { kind: "shot", image: "shots/shot-20261127T021000Z-0000abcd.jpg" } as never);
    expect(load).toHaveBeenNthCalledWith(1, "2026-11-27", "mine", "mine-0123456789ab.png");
    expect(load).toHaveBeenNthCalledWith(2, "2026-11-27", "shot", "shot-20261127T021000Z-0000abcd.jpg");
    setPhotoLoader(null);
  });
});
