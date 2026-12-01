import { fireEvent, render, screen } from "@testing-library/svelte";
import { describe, expect, it } from "vitest";
import UpdateBanner from "../lib/UpdateBanner.svelte";
import Updates from "../lib/settings/Updates.svelte";
import { setLang } from "../lib/i18n.svelte";
import { upd } from "../lib/update-state.svelte";
import { inline, isNewer, noteLines, notesFor, percent, plain, type UpdateStatus } from "../lib/updates";
import NoteLine from "../lib/NoteLine.svelte";

const status = (over: Partial<UpdateStatus> = {}): UpdateStatus => ({
  auto: true,
  channel: "preview",
  channels: ["preview", "stable"],
  current: "0.10.0",
  last_check_utc: "2026-12-02T09:15:00Z",
  last_error: null,
  available: null,
  snoozed: false,
  feed: "https://github.com/kubade123/pipe-story/releases/download/updates-preview/latest.json",
  installing: false,
  ...over,
});
const info = { version: "0.10.1", current: "0.10.0", notes: { en: "- Faster mornings\n- **Fix**: tray, *Later* works", id: "- Pagi lebih cepat" } };

describe("version compare", () => {
  it("offers only newer versions", () => {
    expect(isNewer("0.10.0", "0.9.1")).toBe(true);
    expect(isNewer("0.10.1", "0.10.0")).toBe(true);
    expect(isNewer("1.0.0", "0.99.9")).toBe(true);
    expect(isNewer("v0.10.0", "0.9.0")).toBe(true);
    expect(isNewer("0.10.0", "0.10.0")).toBe(false);
    expect(isNewer("0.9.9", "0.10.0")).toBe(false);
    expect(isNewer("0.10.0-preview", "0.10.0")).toBe(false);
    expect(isNewer("0.10.0", "0.10.0-preview")).toBe(true);
    expect(isNewer("x", "0.1.0")).toBe(false);
  });
});

describe("notes", () => {
  it("picks the app language, else English", () => {
    expect(notesFor(info, "id")).toBe("- Pagi lebih cepat");
    expect(notesFor(info, "en")).toContain("Faster");
    expect(notesFor({ ...info, notes: { en: "x" } }, "id")).toBe("x");
    expect(notesFor(null)).toBe("");
  });
  it("turns a Markdown list into lines", () => {
    expect(noteLines("## 0.10.1\n- Faster mornings\n* **Fix**: tray\n\n")).toEqual(["Faster mornings", "**Fix**: tray"]);
  });
  it("renders a safe Markdown subset: bold, italic, https links, never HTML", () => {
    expect(inline("**Updates** arrive: *What's new*, _Later_ and [notes](https://github.com/x)")).toEqual([
      { text: "Updates", bold: true }, { text: " arrive: " }, { text: "What's new", italic: true }, { text: ", " },
      { text: "Later", italic: true }, { text: " and " }, { text: "notes", href: "https://github.com/x" },
    ]);
    expect(plain("*Install & restart* or *Later*")).toBe("Install & restart or Later");
    expect(plain("snake_case_name stays, 2 * 3 * 4 stays")).toBe("snake_case_name stays, 2 * 3 * 4 stays");
    expect(inline("[x](javascript:alert(1))").some((s) => s.href)).toBe(false);
    render(NoteLine, { line: "<img src=x onerror=alert(1)> **bold** [a](https://e.x)" });
    expect(document.querySelector("img")).toBeNull();
    expect(document.body.textContent).toContain("<img src=x onerror=alert(1)> bold a");
    expect(document.querySelector("b")?.textContent).toBe("bold");
    expect(document.querySelector("a")?.getAttribute("href")).toBe("https://e.x");
  });
  it("download percent", () => {
    expect(percent({ stage: "download", received: 50, total: 200 })).toBe(25);
    expect(percent({ stage: "download", received: 5 })).toBe(null);
    expect(percent({ stage: "installing" })).toBe(null);
  });
});

describe("banner", () => {
  it("shows the version, What's new and the two choices", async () => {
    setLang("en");
    upd.status = status({ available: info });
    upd.progress = null;
    upd.hidden = false;
    render(UpdateBanner, { page: () => "home" });
    expect(screen.getByText("PipeStory 0.10.1 is ready")).toBeTruthy();
    expect(screen.getByText("Install & restart")).toBeTruthy();
    await fireEvent.click(screen.getByText("What's new"));
    expect(screen.getByText("Faster mornings")).toBeTruthy();
    expect(screen.getByTestId("update-notes").textContent).not.toContain("*");
    await fireEvent.click(document.querySelector('[data-action="update-later"]')!);
    expect(screen.queryByTestId("update-banner")).toBeNull();
  });
  it("shows download progress", () => {
    setLang("id");
    upd.status = status({ available: info });
    upd.progress = { stage: "download", received: 27_000_000, total: 54_000_000 };
    render(UpdateBanner, { page: () => "home" });
    expect(screen.getByTestId("update-banner").textContent).toContain("Mengunduh PipeStory 0.10.1");
    expect(screen.getByRole("progressbar").getAttribute("aria-valuenow")).toBe("50");
    upd.progress = null;
  });
  it("is not shown without an update", () => {
    upd.status = status();
    upd.progress = null;
    render(UpdateBanner, { page: () => "home" });
    expect(screen.queryByTestId("update-banner")).toBeNull();
  });
});

describe("Settings › App › Updates", () => {
  it("says what is sent, the toggle and the channel", () => {
    setLang("en");
    upd.status = status({ auto: false });
    render(Updates);
    const box = screen.getByTestId("updates").textContent ?? "";
    expect(box).toContain("Nothing about you or your journal is sent");
    expect(box).toContain("This is PipeStory 0.10.0");
    expect((document.getElementById("u-auto") as HTMLInputElement).checked).toBe(false);
    expect((document.getElementById("u-channel") as HTMLSelectElement).value).toBe("preview");
    expect(screen.getByTestId("update-off")).toBeTruthy();
  });
  it("names a refused signature", () => {
    setLang("id");
    upd.status = status({ last_error: { key: "signature", detail: "x" } });
    render(Updates);
    expect(screen.getByRole("alert").textContent).toContain("tidak ditandatangani dengan kunci PipeStory");
  });
});
