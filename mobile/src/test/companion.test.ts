import { fireEvent, render, screen } from "@testing-library/svelte";
import { describe, expect, it, vi } from "vitest";
import Companion from "../Companion.svelte";
import { ago, defaultNoteDay } from "../lib/phone";

describe("phone companion screens (in-browser stand-in)", () => {
  it("pairs with a code, lists and opens an episode, saves a note, syncs, shows what is collected", async () => {
    vi.stubGlobal("scrollTo", () => {});
    render(Companion);
    expect(await screen.findByRole("heading", { name: "Pair with your PC" })).toBeTruthy();
    await fireEvent.click(screen.getByRole("button", { name: "Enter code instead" }));
    await fireEvent.input(screen.getByLabelText(/Pairing code/), { target: { value: "not a code" } });
    await fireEvent.click(screen.getByRole("button", { name: "Pair" }));
    expect(await screen.findByText("This is not a PipeStory pairing code.")).toBeTruthy();
    // a PC the phone cannot reach: actionable help and a retry, not only the error
    await fireEvent.input(screen.getByLabelText(/Pairing code/), { target: { value: "pipestory-pair:v1?h=10.9.9.9&p=47823" } });
    await fireEvent.click(screen.getByRole("button", { name: "Pair" }));
    const help = await screen.findByTestId("reach-help");
    expect(help.textContent).toContain("same Wi-Fi");
    expect(help.textContent).toContain("VPN off");
    expect(help.textContent).toContain("Private");
    expect(screen.getByRole("button", { name: "Try again" })).toBeTruthy();
    await fireEvent.input(screen.getByLabelText(/Pairing code/), { target: { value: "pipestory-pair:v1?h=192.168.1.20&p=47823" } });
    await fireEvent.click(screen.getByRole("button", { name: "Pair" }));

    const first = await screen.findByText("The Byzantine Morning");
    expect(screen.getByTestId("usage-card")).toBeTruthy();
    await fireEvent.click(first.closest("button")!);
    expect(await screen.findByTestId("episode")).toBeTruthy();
    expect(screen.queryByRole("group", { name: "Narrator voice" })).toBeNull(); // voices are rewritten on the PC
    // M7: the modes the PC built appear as read-only tabs (no confirm, no answer, no rewrite)
    await fireEvent.click(await screen.findByTestId("mode-tab-portfolio"));
    expect(await screen.findByTestId("mode-page-portfolio")).toBeTruthy();
    expect(screen.getAllByTestId("pf-entry").length).toBeGreaterThan(0);
    expect(screen.queryByTestId("pf-confirm")).toBeNull();
    expect(screen.queryByTestId("mode-regenerate")).toBeNull();
    expect(screen.getByText(/Open PipeStory on the PC/)).toBeTruthy();
    await fireEvent.click(screen.getByTestId("mode-tab-learner"));
    expect(await screen.findByTestId("mode-page-learner")).toBeTruthy();
    expect(screen.queryByTestId("review-remembered")).toBeNull();
    expect(screen.queryByTestId("mode-tab-balance")).toBeNull(); // not built on the PC: no tab
    await fireEvent.click(screen.getByTestId("mode-tab-story"));
    expect(await screen.findByTestId("episode")).toBeTruthy();

    await fireEvent.click(screen.getByRole("button", { name: "Note" }));
    await fireEvent.input(screen.getByLabelText("What should the story know?"), { target: { value: "Lunch with the team." } });
    await fireEvent.click(screen.getByRole("button", { name: "Save text note" }));
    expect(await screen.findByText(/goes to your PC with the next sync/)).toBeTruthy();

    await fireEvent.click(screen.getByRole("button", { name: "Sync" }));
    expect(screen.getByTestId("queued").textContent).toContain("1 note");
    await fireEvent.click(screen.getByRole("button", { name: "Sync now" }));
    expect(await screen.findByText(/Sent 0 app sessions and 0 notes/)).toBeTruthy();

    await fireEvent.click(screen.getByRole("button", { name: "Settings" }));
    expect(screen.getByTestId("collected").textContent).toContain("Never collected");
    expect(screen.getByRole("button", { name: "Unpair from this PC" })).toBeTruthy();
  });

  it("helpers", () => {
    expect(defaultNoteDay(new Date(2026, 10, 28, 9, 0))).toBe("2026-11-28");
    expect(defaultNoteDay(new Date(2026, 10, 28, 1, 30))).toBe("2026-11-27"); // before 04:00 still belongs to the 27th
    expect(ago(null)).toBe("never");
    expect(ago(new Date(Date.now() - 120_000).toISOString())).toBe("2 min ago");
  });
});
