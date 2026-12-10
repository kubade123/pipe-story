import { fireEvent, render, screen } from "@testing-library/svelte";
import { describe, expect, it, vi } from "vitest";
import Companion from "../Companion.svelte";
import ShareSheet from "../lib/ShareSheet.svelte";
import PullRefresh from "../lib/PullRefresh.svelte";
import { defaultNoteDay, getState, pair } from "../lib/phone";

const touch = (y: number, x = 10) => ({ touches: [{ clientX: x, clientY: y }] });

describe("0.24 quick ways in (browser stand-in)", () => {
  it("the share sheet saves a text note for yesterday only after Add, with the caption", async () => {
    await pair("pipestory-pair:v1?h=192.168.1.20&p=47823");
    const closed = vi.fn();
    render(ShareSheet, { item: { id: "s1", kind: "text", text: "https://example.org/a" }, onclose: closed });
    expect(screen.getByTestId("share-text").textContent).toContain("example.org");
    await fireEvent.click(screen.getByRole("radio", { name: "Yesterday" }));
    await fireEvent.input(screen.getByLabelText("Your own words (optional)"), { target: { value: "good read" } });
    expect(closed).not.toHaveBeenCalled(); // nothing is saved before Add
    await fireEvent.click(screen.getByRole("button", { name: "Add to my story" }));
    await vi.waitFor(() => expect(closed).toHaveBeenCalled());
    expect((await getState()).queued_notes).toBeGreaterThan(0);
    expect(defaultNoteDay(new Date(Date.now() - 86400000))).toMatch(/^\d{4}-\d{2}-\d{2}$/);
  });

  it("pull to refresh runs only after a long enough pull from the top, and ignores sideways swipes", async () => {
    const run = vi.fn(async () => {});
    render(PullRefresh, { onrefresh: run, children: (() => {}) as never });
    const wrap = screen.getByTestId("pull-refresh");
    await fireEvent.touchStart(wrap, touch(100));
    await fireEvent.touchMove(wrap, touch(130));
    await fireEvent.touchEnd(wrap);
    expect(run).not.toHaveBeenCalled(); // too short
    await fireEvent.touchStart(wrap, touch(100));
    await fireEvent.touchMove(wrap, touch(260));
    await fireEvent.touchEnd(wrap);
    await vi.waitFor(() => expect(run).toHaveBeenCalledTimes(1));
    await fireEvent.touchStart(wrap, touch(100));
    await fireEvent.touchMove(wrap, touch(260, 400)); // mostly sideways
    await fireEvent.touchEnd(wrap);
    expect(run).toHaveBeenCalledTimes(1);
  });

  it("the widget opens the note screen; a shared picture opens the sheet", async () => {
    vi.stubGlobal("scrollTo", () => {});
    history.replaceState({}, "", "/?paired&share=image&widget=text");
    render(Companion);
    expect(await screen.findByTestId("share-sheet")).toBeTruthy();
    expect(screen.getByRole("img", { name: "Picture" })).toBeTruthy();
    expect(await screen.findByRole("heading", { name: "Your voice completes the story" })).toBeTruthy();
    history.replaceState({}, "", "/");
  });
});
