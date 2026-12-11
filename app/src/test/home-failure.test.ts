// I2: a failed morning build shows on Home in plain words with a "Try again" button.
import { fireEvent, render, screen, waitFor } from "@testing-library/svelte";
import { describe, expect, it, vi } from "vitest";

const FAIL = { date: "2026-11-28", at: "", tries: 4, kind: "network", template: false, reason: "Traceback boom", why: "The storyteller could not be reached (network or service problem)." };
const api = vi.hoisted(() => ({
  onThisDay: vi.fn(async () => ({ date: "", episodes: [], stars: { episode: false, acts: [] } })),
  agoToday: vi.fn(async () => []),
  searchAll: vi.fn(),
  buildStatus: vi.fn(),
  runJob: vi.fn(async (_args: string[], _line: (l: string) => void) => ({ code: 0, stderr: "" })),
  onAppEvent: vi.fn(async () => () => {}),
}));
vi.mock("../lib/api", () => api);

import Home from "../lib/Home.svelte";

describe("failed morning build on Home", () => {
  it("says why without the raw error, and Try again rebuilds that day", async () => {
    api.buildStatus.mockResolvedValueOnce(FAIL).mockResolvedValue(null);
    const onbuilt = vi.fn();
    render(Home, { index: [], onopen: () => {}, onbuilt });
    const box = await screen.findByTestId("build-failed");
    expect(box.textContent).toContain("could not be built");
    expect(box.textContent).toContain("could not be reached");
    expect(box.textContent).not.toContain("Traceback");
    await fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    await waitFor(() => expect(onbuilt).toHaveBeenCalledWith("2026-11-28"));
    expect(api.runJob.mock.calls[0][0]).toEqual(["run", "--date", "2026-11-28", "--force"]);
    expect(screen.queryByTestId("build-failed")).toBeNull();
  });
  it("shows nothing when the build is fine", async () => {
    api.buildStatus.mockResolvedValue(null);
    render(Home, { index: [], onopen: () => {} });
    await waitFor(() => expect(api.buildStatus).toHaveBeenCalled());
    expect(screen.queryByTestId("build-failed")).toBeNull();
  });
});
