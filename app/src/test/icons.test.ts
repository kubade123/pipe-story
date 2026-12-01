import { render, screen, waitFor } from "@testing-library/svelte";
import { afterEach, describe, expect, it, vi } from "vitest";
import day from "../../public/demo/stats/day.2026-11-29.en.json";

const api = vi.hoisted(() => ({ statsShow: vi.fn(), statsApp: vi.fn(), pickSources: vi.fn() }));
vi.mock("../lib/api", () => api);

import StatsPage from "../lib/stats/StatsPage.svelte";
import Picker from "../lib/settings/Picker.svelte";
import { appIcon, castIcon, icons, setIconSource, siteIcon } from "../lib/icons.svelte";
import { loadPicks } from "../lib/settings/pick-sources.svelte";
import { setLang } from "../lib/i18n.svelte";

const PNG = (c: string) => `data:image/png;base64,${c}`;
// what this PC has: the exe's icon, the phone's icon, Chrome's favicon; nothing for the rest
const ON_PC: Record<string, Record<string, string>> = {
  apps: { "Code.exe": PNG("CODE"), "com.instagram.android": PNG("INSTA") },
  names: {},
  sites: { "github.com": PNG("GH") },
};

function fake() {
  const calls: { apps: string[]; names: string[]; sites: string[] }[] = [];
  setIconSource(async (q) => {
    calls.push(structuredClone(q));
    const pick = (k: "apps" | "names" | "sites") => Object.fromEntries(q[k].filter((x) => ON_PC[k][x]).map((x) => [x, ON_PC[k][x]]));
    return { apps: pick("apps"), names: pick("names"), sites: pick("sites") };
  });
  return calls;
}

afterEach(() => setIconSource(null));

describe("real icons (0.14)", () => {
  it("asks in the background, once per key, batched; unknown keys keep their tile", async () => {
    const calls = fake();
    // first render: nothing yet (the list never waits)
    expect(appIcon(["Code.exe"])).toBeNull();
    expect(appIcon("Nope.exe")).toBeNull();
    expect(siteIcon("www.github.com")).toBeNull();
    expect(siteIcon("[ip]")).toBeNull();
    await waitFor(() => expect(icons.apps["Code.exe"]).toBe(PNG("CODE")));
    expect(calls).toEqual([{ apps: ["Code.exe", "Nope.exe"], names: [], sites: ["github.com"] }]);
    expect(appIcon(["Nope.exe", "Code.exe"])).toBe(PNG("CODE"));
    expect(siteIcon("github.com")).toBe(PNG("GH"));
    expect(icons.apps["Nope.exe"]).toBeNull();
    // asked again: answered from memory, no second call
    appIcon("Nope.exe");
    await new Promise((r) => setTimeout(r, 60));
    expect(calls.length).toBe(1);
    expect(castIcon("app:com.instagram.android")).toBeNull();
    await waitFor(() => expect(castIcon("app:com.instagram.android")).toBe(PNG("INSTA")));
    expect(castIcon("domain:github.com")).toBe(PNG("GH"));
    expect(castIcon("file:model.py")).toBeNull();
  });

  it("a failing source leaves the letter tiles", async () => {
    setIconSource(async () => {
      throw new Error("no icons");
    });
    expect(appIcon("Code.exe")).toBeNull();
    await waitFor(() => expect(icons.apps["Code.exe"]).toBeNull());
  });

  it("Stats: the app's own icon where the PC has one, the letter tile elsewhere; favicons for sites", async () => {
    fake();
    setLang("en");
    const page = structuredClone(day);
    page.summary.sites = [{ domain: "github.com", sec: 1800, visits: 12, category: "work", pct: 60 }, { domain: "news.example", sec: 1200, visits: 4, category: "news", pct: 40 }] as never;
    api.statsShow.mockResolvedValue(page);
    render(StatsPage, {});
    const apps = await screen.findByTestId("stats-apps");
    await waitFor(() => expect(apps.querySelector('[data-app="VS Code"] img[data-icon]')?.getAttribute("src")).toBe(PNG("CODE")));
    expect(apps.querySelector('[data-app="Instagram"] img[data-icon]')?.getAttribute("src")).toBe(PNG("INSTA"));
    const slack = apps.querySelector('[data-app="Slack"]');
    expect(slack?.querySelector("img")).toBeNull();
    expect(slack?.querySelector(".mono")?.textContent).toBe("SL");
    const sites = screen.getByTestId("stats-sites");
    await waitFor(() => expect(sites.querySelector("img[data-icon]")?.getAttribute("src")).toBe(PNG("GH")));
    expect(sites.querySelectorAll("img[data-icon]").length).toBe(1); // news.example: no favicon on this PC, its tile stays
  });

  it("Picker: recorded apps and sites get their icons too", async () => {
    fake();
    api.pickSources.mockResolvedValue({
      busy: false, days: 90,
      apps: { recorded: [{ key: "Code.exe", name: "VS Code", week_sec: 3600 }, { key: "Mystery.exe", name: "Mystery" }], installed: [], phone: [] },
      sites: [{ key: "github.com", visits: 9 }],
    });
    await loadPicks(true);
    render(Picker, { id: "ic-apps", kind: "apps", value: ["Code.exe"] });
    await screen.findAllByText("VS Code");
    await waitFor(() => expect(document.querySelector('[data-chip="Code.exe"] img[data-icon]')?.getAttribute("src")).toBe(PNG("CODE")));
    expect(document.querySelector('#ic-apps-list [data-key="Code.exe"] img[data-icon]')).toBeTruthy();
    expect(document.querySelector('#ic-apps-list [data-key="Mystery.exe"] .letter')?.textContent).toBe("M");
    render(Picker, { id: "ic-sites", kind: "sites", value: [] });
    await waitFor(() => expect(document.querySelector('#ic-sites-list [data-key="github.com"] img[data-icon]')?.getAttribute("src")).toBe(PNG("GH")));
  });
});
