import { fireEvent, render, screen, waitFor } from "@testing-library/svelte";
import { beforeEach, describe, expect, it, vi } from "vitest";

const api = vi.hoisted(() => ({ pickSources: vi.fn() }));
vi.mock("../lib/api", () => api);

import Picker from "../lib/settings/Picker.svelte";
import { loadPicks } from "../lib/settings/pick-sources.svelte";

const SRC = {
  busy: false, days: 90,
  apps: {
    recorded: [{ key: "chrome.exe", name: "Chrome", week_sec: 7800, total_sec: 9000 }, { key: "Code.exe", name: "VS Code", week_sec: 3600, total_sec: 3600 }],
    installed: [{ key: "chrome.exe", name: "Google Chrome", icon: "data:image/png;base64,AAA" }, { key: "KeePassXC.exe", name: "KeePassXC" }],
    phone: [{ key: "com.instagram.android", name: "Instagram", week_sec: 600, total_sec: 600 }],
  },
  sites: [{ key: "github.com", visits: 9, week_visits: 3 }],
};

beforeEach(async () => {
  api.pickSources.mockReset();
  api.pickSources.mockResolvedValue(structuredClone(SRC));
  await loadPicks(true);
});

const box = () => document.getElementById("pv-apps") as HTMLInputElement;
const options = () => [...document.querySelectorAll<HTMLElement>('#pv-apps-list [role="option"]')];

describe("Picker", () => {
  it("search 'chr', pick Chrome with the keyboard: a chip, a change event, the value", async () => {
    const value = ["KeePassXC.exe", "Mystery.exe", "KeePass*.exe"];
    const onchange = vi.fn();
    const { container } = render(Picker, { id: "pv-apps", kind: "apps", value });
    container.addEventListener("change", onchange);
    await screen.findByText("Google Chrome");
    // existing typed values are chips; the unknown one is marked, the pattern counts matches
    expect(document.querySelector('[data-chip="KeePassXC.exe"]')?.textContent).toContain("KeePassXC");
    expect(document.querySelector('[data-chip="Mystery.exe"] [data-tag]')?.textContent).toBe("not seen yet");
    expect(document.querySelector('[data-chip="KeePass*.exe"] [data-tag]')?.textContent).toBe("pattern · matches 1");
    // usage on the list, phone badge
    expect(document.querySelector('[data-key="chrome.exe"]')?.textContent).toContain("2h 10m this week");
    expect(document.querySelector('[data-key="com.instagram.android"]')?.textContent).toContain("Phone");
    await fireEvent.input(box(), { target: { value: "chr" } });
    expect(options().map((o) => o.dataset.key ?? "custom")).toEqual(["chrome.exe", "custom"]);
    expect(box().getAttribute("aria-activedescendant")).toBe("pv-apps-list-0");
    await fireEvent.keyDown(box(), { key: "Enter" });
    await waitFor(() => expect(document.querySelector('[data-chip="chrome.exe"]')).toBeTruthy());
    expect(document.querySelector('[data-chip="chrome.exe"]')!.textContent).toContain("Google Chrome");
    expect(document.querySelector('[data-key="chrome.exe"]')!.getAttribute("aria-selected")).toBe("true");
    expect(onchange).toHaveBeenCalled();
    // Enter again unpicks; Esc clears the search and does not reach the side panel
    await fireEvent.keyDown(box(), { key: "Enter" });
    await waitFor(() => expect(document.querySelector('[data-chip="chrome.exe"]')).toBeNull());
    const outer = vi.fn();
    container.addEventListener("keydown", outer);
    await fireEvent.keyDown(box(), { key: "Escape" });
    expect(box().value).toBe("");
    expect(outer).not.toHaveBeenCalled();
  });

  it("arrow keys move, wrap, and a click toggles", async () => {
    render(Picker, { id: "pv-apps", kind: "apps", value: [] });
    await screen.findByText("Google Chrome");
    await fireEvent.keyDown(box(), { key: "ArrowDown" });
    expect(box().getAttribute("aria-activedescendant")).toBe("pv-apps-list-0");
    await fireEvent.keyDown(box(), { key: "ArrowUp" });
    expect(box().getAttribute("aria-activedescendant")).toBe(`pv-apps-list-${options().length - 1}`);
    await fireEvent.click(options()[0]);
    await waitFor(() => expect(document.querySelectorAll("[data-chip]").length).toBe(1));
    await fireEvent.click(screen.getByRole("button", { name: /^Remove / }));
    await waitFor(() => expect(document.querySelectorAll("[data-chip]").length).toBe(0));
  });

  it("adds a custom wildcard site; refuses a bad one with the pipeline's rule", async () => {
    render(Picker, { id: "pv-doms", kind: "sites", value: [] });
    await screen.findByText("github.com");
    const b = document.getElementById("pv-doms") as HTMLInputElement;
    await fireEvent.input(b, { target: { value: "not a domain!!" } });
    await fireEvent.keyDown(b, { key: "Enter" });
    expect((await screen.findByTestId("picker-problem")).textContent).toContain("mybank.example");
    expect(document.querySelectorAll("[data-chip]").length).toBe(0);
    await fireEvent.input(b, { target: { value: "*.bank.com" } });
    expect(document.querySelector("[data-custom]")?.textContent).toContain("Add custom: *.bank.com");
    await fireEvent.keyDown(b, { key: "Enter" });
    await waitFor(() => expect(document.querySelector('[data-chip="*.bank.com"]')).toBeTruthy());
    expect(b.value).toBe("");
    expect(document.querySelector('[data-chip="*.bank.com"] [data-tag]')?.textContent).toBe("pattern · matches 0");
  });

  it("phone apps can be left out; the list still opens when the sources fail", async () => {
    render(Picker, { id: "s-apps", kind: "apps", phone: false, value: ["Excel.exe"] });
    await screen.findByText("Google Chrome");
    expect(document.querySelector('[data-key="com.instagram.android"]')).toBeNull();
    api.pickSources.mockRejectedValue(new Error("no pipeline"));
    await loadPicks(true);
    // still a working search box; a typed app is added
    const b = document.getElementById("s-apps") as HTMLInputElement;
    await fireEvent.input(b, { target: { value: "Fiddle" } });
    await fireEvent.keyDown(b, { key: "Enter" });
    await waitFor(() => expect(document.querySelector('[data-chip="Fiddle.exe"]')).toBeTruthy());
  });
});
