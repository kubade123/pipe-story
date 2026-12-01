import { describe, expect, it } from "vitest";
import { check, checkApp, checkSite, cleanDomain, covers, fold, glob, mergeApps, mergeSites, search, toggle, type PickSources } from "../lib/settings/pick";

const SRC: PickSources = {
  apps: {
    recorded: [
      { key: "Code.exe", name: "VS Code", week_sec: 7200, total_sec: 10800 },
      { key: "chrome.exe", name: "Chrome", week_sec: 4200, total_sec: 9000 },
      { key: "EXCEL.EXE", name: "Excel", week_sec: 0, total_sec: 9000 },
    ],
    installed: [
      { key: "CHROME.EXE", name: "Google Chrome", icon: "data:image/png;base64,AAA" },
      { key: "KeePassXC.exe", name: "KeePassXC" },
      { key: "Kalkulator.exe", name: "Kalkulátor Ceria" },
    ],
    phone: [
      { key: "com.instagram.android", name: "Instagram", week_sec: 9000, total_sec: 9000 },
      { key: "com.whatsapp", name: "WhatsApp", week_sec: 0, total_sec: 600 },
    ],
  },
  sites: [
    { key: "github.com", visits: 5, week_visits: 5 },
    { key: "www.GitHub.com", visits: 2, week_visits: 0 },
    { key: "youtube.com", visits: 40, week_visits: 1 },
  ],
};

describe("merge", () => {
  it("one entry per exe (any case), the Start menu's name, the icon, time added up", () => {
    const apps = mergeApps(SRC.apps);
    const chrome = apps.filter((a) => a.key.toLowerCase() === "chrome.exe");
    expect(chrome).toHaveLength(1);
    expect(chrome[0]).toMatchObject({ key: "chrome.exe", name: "Google Chrome", aliases: ["Chrome"], icon: "data:image/png;base64,AAA", recorded: true, installed: true, phone: false, week_sec: 4200 });
    // used this week first (phone apps too), then the 90 days, then installed A-Z
    expect(apps.map((a) => a.key)).toEqual(["com.instagram.android", "Code.exe", "chrome.exe", "EXCEL.EXE", "com.whatsapp", "Kalkulator.exe", "KeePassXC.exe"]);
    expect(apps.find((a) => a.key === "com.whatsapp")?.phone).toBe(true);
  });

  it("leaves phone apps out when asked (screenshots are PC only)", () => {
    expect(mergeApps(SRC.apps, { phone: false }).some((a) => a.phone)).toBe(false);
  });

  it("sites: www. folded, case folded, by visits this week", () => {
    const s = mergeSites(SRC.sites);
    expect(s.map((x) => [x.key, x.visits, x.week_visits])).toEqual([["github.com", 7, 5], ["youtube.com", 40, 1]]);
  });

  it("copes with missing lists", () => {
    expect(mergeApps(undefined)).toEqual([]);
    expect(mergeSites(undefined)).toEqual([]);
    expect(mergeApps({ recorded: [{ key: "", name: "x" }], installed: [], phone: [] })).toEqual([]);
  });
});

describe("search", () => {
  const apps = mergeApps(SRC.apps);
  it("type-ahead on the name, other names and the exe", () => {
    expect(search(apps, "chr").map((a) => a.key)).toEqual(["chrome.exe"]);
    expect(search(apps, "GOOGLE")[0].key).toBe("chrome.exe");
    expect(search(apps, "vs code")[0].key).toBe("Code.exe");
    expect(search(apps, "excel.exe")[0].key).toBe("EXCEL.EXE");
    expect(search(apps, "instagram.android")[0].key).toBe("com.instagram.android");
    expect(search(apps, "zzz")).toEqual([]);
  });
  it("ignores case and accents", () => {
    expect(fold("Kalkulátor ÇERİA")).toBe("kalkulator ceria");
    expect(search(apps, "kalkulator")[0].key).toBe("Kalkulator.exe");
    expect(search(apps, "KALKULÁTOR")[0].key).toBe("Kalkulator.exe");
  });
  it("a name that starts with the query comes before one that only contains it", () => {
    const r = search(apps, "c");
    // "Chrome" starts with c; then a word of "VS Code" and the package name, by use
    expect(r.map((a) => a.key).slice(0, 3)).toEqual(["chrome.exe", "com.instagram.android", "Code.exe"]);
    expect(r.findIndex((a) => a.key === "Code.exe")).toBeLessThan(r.findIndex((a) => a.key === "Kalkulator.exe"));
  });
  it("an empty query keeps the usual order", () => {
    expect(search(apps, "  ")).toEqual(apps);
  });
});

describe("matching and custom entries", () => {
  it("glob like pipestory.patterns", () => {
    expect(glob("KeePass*.exe", "keepassxc.EXE")).toBe(true);
    expect(glob("*.bank.example", "www.bank.example")).toBe(true);
    expect(glob("*.bank.example", "bank.example")).toBe(false);
    expect(glob("a?c", "abc")).toBe(true);
    expect(glob("a.c", "abc")).toBe(false);
  });
  it("covers: exact apps, sites with their subdomains, patterns", () => {
    expect(covers("Chrome.exe", "chrome.exe", "apps")).toBe(true);
    expect(covers("chrome", "chrome.exe", "apps")).toBe(false);
    expect(covers("example.com", "mail.example.com", "sites")).toBe(true);
    expect(covers("*.example.com", "mail.example.com", "sites")).toBe(true);
    expect(covers("", "x", "sites")).toBe(false);
  });
  it("apps: file names, packages, patterns; a bare name gets .exe; a path its file name", () => {
    expect(checkApp("KeePassXC.exe")).toEqual({ ok: true, value: "KeePassXC.exe" });
    expect(checkApp("  KeePassXC ")).toEqual({ ok: true, value: "KeePassXC.exe" });
    expect(checkApp('"C:\\Program Files\\KeePassXC\\KeePassXC.exe"')).toEqual({ ok: true, value: "KeePassXC.exe" });
    expect(checkApp("KeePass*")).toEqual({ ok: true, value: "KeePass*" });
    expect(checkApp("com.example.app")).toEqual({ ok: true, value: "com.example.app" });
    expect(checkApp("a,b.exe").ok).toBe(false);
    expect(checkApp("").ok).toBe(false);
    expect(checkApp("bad|name.exe").ok).toBe(false);
  });
  it("sites: cleaned like the pipeline (scheme, path, www, case)", () => {
    expect(cleanDomain("https://WWW.MyBank.example/login?x=1")).toBe("mybank.example");
    expect(checkSite("*.bank.com")).toEqual({ ok: true, value: "*.bank.com" });
    expect(checkSite("https://github.com/kubade")).toEqual({ ok: true, value: "github.com" });
    expect(checkSite("not a domain!!").ok).toBe(false);
    expect(checkSite("localhost").ok).toBe(false);
    expect(check("sites", "docs.*")).toEqual({ ok: true, value: "docs.*" });
  });
  it("toggle adds once and removes any case", () => {
    expect(toggle(["a.exe"], "B.exe")).toEqual(["a.exe", "B.exe"]);
    expect(toggle(["Chrome.exe", "a.exe"], "chrome.exe")).toEqual(["a.exe"]);
  });
});
