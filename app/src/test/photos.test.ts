import { fireEvent, render, screen, waitFor } from "@testing-library/svelte";
import { describe, expect, it, vi } from "vitest";

const api = vi.hoisted(() => ({ readShot: vi.fn() }));
vi.mock("../lib/api", () => api);

import Polaroid from "../lib/Polaroid.svelte";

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
    expect(screen.queryByRole("button")).toBeNull();
  });
});
