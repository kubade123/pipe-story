#!/usr/bin/env node
// Every screen of the 0.9 desktop UI and the 0.8 phone UI in a real browser (Chromium),
// built with vite and run on the browser stand-ins (app/src/lib/mock.ts, mobile/src/lib/phone.ts)
// with the demo week (app/public/demo). For each language (English light, Bahasa
// Indonesia dark) and width (desktop 1440 px, phone 412 px): a screenshot per screen and
// content checks whose expected text comes from the translation files, plus: no
// console errors and no sideways scrolling. The installed Windows app is tested by
// tools/ui-e2e/ui_test.py; the Android app by tools/android-e2e/android_test.py.
//
//   (cd app && npx vite build) && (cd mobile && npx vite build)
//   cd tools/web-e2e && npm ci && npx playwright install chromium && node web_test.mjs --out web-screenshots
import { createServer } from "node:http";
import { readFileSync, existsSync, mkdirSync, writeFileSync } from "node:fs";
import { extname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { chromium } from "playwright";

const ROOT = resolve(fileURLToPath(new URL("../..", import.meta.url)));
const arg = (k, d) => { const i = process.argv.indexOf(k); return i > 0 ? process.argv[i + 1] : d; };
const OUT = resolve(arg("--out", "web-screenshots"));
const ONLY = arg("--only", "");
mkdirSync(OUT, { recursive: true });

// ---------------------------------------------------------------- strings --
const CAT = Object.fromEntries(["en", "id"].map((l) => [l, JSON.parse(readFileSync(join(ROOT, "pipeline/pipestory/locales", `${l}.json`), "utf-8"))]));
function T(lang, key, params = {}) {
  let v = key.split(".").reduce((o, k) => (o ? o[k] : undefined), CAT[lang]);
  if (v === undefined) throw new Error(`no key ${key}`);
  if (typeof v === "object") v = v[params.count === 1 && v.one ? "one" : "other"];
  return String(v).replace(/\{(\w+)\}/g, (m, k) => (k in params ? String(params[k]) : m));
}

// ---------------------------------------------------------------- server --
const TYPES = { ".html": "text/html", ".js": "text/javascript", ".css": "text/css", ".json": "application/json", ".woff2": "font/woff2", ".svg": "image/svg+xml", ".png": "image/png" };
function serve(dir) {
  return new Promise((ok) => {
    const s = createServer((req, res) => {
      let p = join(dir, decodeURIComponent(new URL(req.url, "http://x").pathname));
      if (!existsSync(p) || p.endsWith("/")) p = join(dir, "index.html");
      res.writeHead(200, { "content-type": TYPES[extname(p)] ?? "application/octet-stream" });
      res.end(readFileSync(p));
    }).listen(0, "127.0.0.1", () => ok(`http://127.0.0.1:${s.address().port}`));
  });
}

// ----------------------------------------------------------------- checks --
const results = [];
let failures = 0;
function check(ok, what) {
  if (!ok) failures++;
  return { ok: !!ok, what };
}

async function run() {
  const app = await serve(join(ROOT, "app/dist"));
  const phone = await serve(join(ROOT, "mobile/dist"));
  const browser = await chromium.launch({ executablePath: process.env.CHROME || undefined });
  for (const [lang, theme] of [["en", "light"], ["id", "dark"]]) {
    for (const [width, height, size] of [[1440, 900, "desktop"], [412, 915, "phone"]]) {
      const ctx = await browser.newContext({ viewport: { width, height }, deviceScaleFactor: size === "phone" ? 2 : 1, locale: lang === "id" ? "id-ID" : "en-US", colorScheme: theme, reducedMotion: "reduce" });
      await ctx.addInitScript(() => { try { localStorage.clear(); } catch { /* */ } });
      if (!process.env.PHONE_ONLY) await desktopScreens(ctx, app, lang, size);
      await phoneScreens(ctx, phone, lang, size);
      await ctx.close();
    }
  }
  await browser.close();
}

async function page(ctx, url) {
  const p = await ctx.newPage();
  p.errors = [];
  p.on("pageerror", (e) => p.errors.push(e.message));
  p.on("console", (m) => { if (m.type() === "error") p.errors.push(m.text()); });
  await p.goto(url);
  return p;
}

async function shot(p, name, lang, size, checks) {
  if (ONLY && !name.includes(ONLY)) return;
  await p.waitForTimeout(250);
  const body = (await p.evaluate(() => document.body.innerText)).toLowerCase();
  const all = [];
  for (const c of checks) {
    if (typeof c === "string") all.push(check(body.includes(c.toLowerCase()), `shows "${c}"`));
    else all.push(check(c[0], c[1]));
  }
  const sw = await p.evaluate(() => document.documentElement.scrollWidth);
  const w = p.viewportSize().width;
  all.push(check(sw <= w, `no sideways scrolling (${sw} <= ${w})`));
  all.push(check(!p.errors.length, `no console errors ${p.errors.length ? JSON.stringify(p.errors.slice(0, 3)) : ""}`));
  p.errors.length = 0;
  const file = `${lang}-${size}-${name}.png`;
  await p.screenshot({ path: join(OUT, file), fullPage: !name.includes("viewer") && (size === "desktop" || !name.includes("drawer")) });
  const bad = all.filter((c) => !c.ok);
  results.push({ lang, size, name, png: file, checks: all });
  console.log(`${bad.length ? "FAIL" : "ok  "} ${lang} ${size} ${name}${bad.length ? ": " + bad.map((c) => c.what).join("; ") : ""}`);
}

// The thumbnail captions: worst-case WCAG contrast of the text against its chip laid over the
// worst possible card color (white under light text, black under dark text), and the size.
const captionContrast = (p) => p.evaluate(() => {
  const rgba = (c) => { const m = c.match(/[\d.]+/g).map(Number); return { r: m[0], g: m[1], b: m[2], a: m.length > 3 ? m[3] : 1 }; };
  const lum = ({ r, g, b }) => { const f = (v) => { v /= 255; return v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4; }; return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b); };
  let min = 99, small = 99;
  for (const el of document.querySelectorAll('[data-testid="thumb"] .cap')) {
    const cs = getComputedStyle(el), fg = rgba(cs.color), bg = rgba(cs.backgroundColor);
    const under = lum(fg) > 0.5 ? 255 : 0;
    const mix = (k) => bg.a * bg[k] + (1 - bg.a) * under;
    const L1 = lum(fg), L2 = lum({ r: mix("r"), g: mix("g"), b: mix("b") });
    min = Math.min(min, (Math.max(L1, L2) + 0.05) / (Math.min(L1, L2) + 0.05));
    small = Math.min(small, parseFloat(cs.fontSize));
  }
  return { min: Math.round(min * 100) / 100, small };
});

// the open side panel and its row use the interface font (M7's global .sub rule once made them monospace)
const panelFontOk = (p) => p.evaluate(() => [...document.querySelectorAll("details[open] > summary .st, details[open] .sheet .sb label, details[open] .sheet .ht b")]
  .every((e) => getComputedStyle(e).fontFamily.startsWith("Inter")));

const visible = (p, sel) => p.evaluate((s) => [...document.querySelectorAll(s)].filter((e) => e.getClientRects().length && getComputedStyle(e).visibility !== "hidden").length, sel);

// ---------------------------------------------------------------- desktop --
async function desktopScreens(ctx, base, L, size) {
  const t = (k, p) => T(L, k, p);
  const narrow = size === "phone";
  const p = await page(ctx, `${base}/?configured`);
  await p.waitForSelector('[data-testid="feed-card"]');
  const nav = async (key) => {
    if (narrow) { await p.click('[data-action="menu"]'); await p.waitForTimeout(250); }
    await p.click(`.side [data-nav="${key}"]`);
    await p.waitForTimeout(200);
  };

  await shot(p, "01-home", L, size, [t("ui.feed.latest"), t("ui.feed.starred"), t("ui.feed.saved"), "The Model That Finally Trained", "Wikipedia, Again",
    [await visible(p, '[data-testid="feed-card"]') === 7, "7 episode rows"],
    await captionContrast(p).then((c) => [c.min >= 4.5 && c.small >= 10.5, `thumbnail captions readable (contrast ${c.min}:1 >= 4.5, ${c.small}px)`]),
    ...(narrow ? [] : [t("ui.nav.home"), t("ui.nav.library"), t("ui.app.lookback"), t("ui.nav.stats"), t("ui.nav.notes"), t("ui.nav.cast"), t("ui.feed.note_title"), t("ui.lookback.proud"), t("ui.feed.this_week"), t("ui.feed.on_this_day")])]);
  await p.click('[data-feed-tab="starred"]');
  await shot(p, "02-home-starred", L, size, [[await visible(p, '[data-testid="feed-card"]') === 2, "2 starred episodes"], "The Tab That Ate the Morning", "Hello, main.rs"]);
  await p.click('[data-feed-tab="latest"]');
  if (narrow) {
    await p.click('[data-action="menu"]');
    await p.waitForTimeout(300);
    await shot(p, "03-drawer", L, size, [t("ui.nav.home"), t("ui.nav.library"), t("ui.app.lookback"), t("ui.nav.cast"), "VS Code", t("ui.app.settings"), t("ui.app.health")]);
    await p.keyboard.press("Escape");
  }
  await p.click('[aria-label="' + t("ui.nav.notifications") + '"]');
  await shot(p, "04-notifications", L, size, [t("ui.nav.alert_ready", { n: 7, title: "The Model That Finally Trained" })]);
  await p.keyboard.press("Escape");

  // search (the top bar's box on wide windows, the search page on narrow ones)
  if (narrow) await p.click('[data-action="search-open"]');
  await p.fill(narrow ? '[data-testid="search-page"]' : '[data-testid="search"]', "wikipedia");
  await p.waitForSelector('[data-testid="search-hits"]');
  await shot(p, "05-search", L, size, ["Wikipedia, Again", t("ui.feed.found", { count: 1 }), t("ui.feed.hit.story"), "rabbit hole", [await visible(p, '[data-testid="search-hits"] li') === 1, "1 result"]]);

  // reader
  await nav("home");
  await p.click('[data-testid="feed-card"] .cbody');
  await p.waitForSelector('[data-testid="episode"] h1');
  await shot(p, "06-reader", L, size, ["The Model That Finally Trained", t("ui.episode.read_time", { count: 1 }).replace("1", ""), t("ui.episode.voice_group"), t("ui.episode.notes_link"),
    "Previously on PipeStory", [await visible(p, ".chapter") >= 3, "3+ acts"], [await visible(p, '[data-testid="polaroid"]') >= 2, "polaroids"],
    ...(narrow ? [] : [t("ui.lookback.season", { year: 2026 }), t("ui.reader.in_this_episode")])]);
  // M7: the day's tabs in the reader
  await p.click('[data-testid="mode-tab-data"]');
  await p.waitForSelector('[data-testid="mode-page-data"]');
  await shot(p, "06b-reader-data", L, size, [t("ui.modes.tabs.story"), t("ui.modes.tabs.portfolio"), t("ui.modes.tabs.learner"), t("ui.modes.data.title"),
    [await p.getAttribute('[data-testid="mode-tab-data"]', "aria-selected") === "true", "the Data tab is selected"]]);
  await p.click('[data-testid="mode-tab-portfolio"]');
  await p.waitForSelector('[data-testid="mode-page-portfolio"]');
  await shot(p, "06c-reader-portfolio", L, size, [[await visible(p, '[data-testid="pf-entry"]') >= 0, "the Portfolio page"]]);
  await p.click('[data-testid="mode-tab-story"]');
  await p.waitForSelector('[data-testid="episode"] h1');
  // 0.13 photos: the owner's pictures beside their acts, straight in the column; Add photo and the
  // Xbox Game Bar suggestions; the full-screen viewer (simulated pictures, app/src/lib/photos-mock.ts)
  await p.waitForSelector('[data-testid="my-photos"]');
  await p.evaluate(() => document.querySelector('[data-photo="mine-00000000a001"]').scrollIntoView({ block: "center" }));
  const photosFit = await p.evaluate(() => [...document.querySelectorAll('.chapter [data-testid="polaroid"]')].every((e) => {
    const r = e.getBoundingClientRect(), b = e.closest(".body").getBoundingClientRect();
    return r.left >= b.left - 1 && r.right <= b.right + 1 && getComputedStyle(e).transform === "none";
  }));
  await shot(p, "06d-reader-photos", L, size, ["Lunch with the team, not YouTube", t("ui.photos.untitled", { time: "16:30" }),
    [await visible(p, '.chapter [data-testid="polaroid"][data-kind="mine"]') === 2, "2 own pictures beside their acts"], [photosFit, "photos sit straight inside the reading column"]]);
  await p.evaluate(() => document.querySelector('[data-testid="my-photos"]').scrollIntoView({ block: "start" }));
  await shot(p, "06e-add-photo", L, size, [t("ui.photos.title"), t("ui.photos.add"), t("ui.photos.count", { n: 2, max: 12 }), t("ui.photos.gamebar_title"),
    t("ui.photos.gamebar_at", { time: "21:14" }), t("ui.photos.add_suggestion"), [await visible(p, '[data-testid="photo-suggestions"] li') === 2, "2 Game Bar suggestions"]]);
  await p.click('[data-testid="photo-suggestions"] [data-action="add-suggestion"]');
  await p.waitForFunction(() => document.querySelectorAll('[data-testid="photo-suggestions"] li').length === 1, null, { timeout: 5000 }).catch(() => null);
  const added = await visible(p, '[data-testid="polaroid"][data-kind="mine"]');
  await p.click('[data-photo="mine-00000000a001"] [data-action="open-photo"]');
  await p.waitForSelector('[data-testid="viewer"] img');
  await shot(p, "06f-viewer", L, size, [t("ui.viewer.close"), t("ui.viewer.fit"), "Lunch with the team, not YouTube", [added === 3, "the suggestion was added (3 own pictures)"],
    [await p.evaluate(() => document.activeElement?.dataset.action === "close-viewer"), "focus moves into the viewer"]]);
  await p.click('[data-action="zoom-in"]');
  await p.click('[data-action="zoom-in"]');
  await shot(p, "06g-viewer-zoomed", L, size, [[await p.evaluate(() => document.querySelector('[data-testid="viewer"] .frame').style.transform.includes("scale(2.25)")), "zoomed in"]]);
  await p.keyboard.press("Escape");
  await p.waitForSelector('[data-testid="viewer"]', { state: "detached" });
  await p.evaluate(() => document.querySelector('[data-testid="commentary"]').scrollIntoView());
  await shot(p, "07-reader-commentary", L, size, ["The loss curve finally bent", t("ui.notes.voice_note")]);
  // 0.15 music: today's soundtrack (simulated songs in the demo day) and the songs of an act
  await p.evaluate(() => document.querySelector('[data-testid="soundtrack"]').scrollIntoView());
  await shot(p, "07b-reader-soundtrack", L, size, [t("story.md.soundtrack"), "Hati-Hati di Jalan", "Lofi Girl", t("ui.episode.on_phone_short"),
    [await visible(p, '[data-testid="track"]') === 5, "5 songs"], [await visible(p, '[data-testid="act-songs"]') >= 2, "songs under the acts"]]);
  // the episode told by the owner's own storyteller, written in Indonesian
  await nav("home");
  await p.click('[data-testid="feed-card"][data-date="2026-11-26"] .cbody');
  await p.waitForSelector('[data-testid="episode"] h1');
  await shot(p, "08-reader-own-storyteller", L, size, ["Lagu untuk kamu yang masih melek jam satu", T("id", "ui.episode.told_by", { name: "Mbak Senja" }), "Sebelumnya di PipeStory"]);
  await p.evaluate(() => document.querySelector('[data-testid="soundtrack"]').scrollIntoView());
  await shot(p, "08b-reader-soundtrack-id", L, size, [t("story.md.soundtrack"), "Evaluasi", "Hindia", t("ui.episode.on_phone_short")]);

  // cast, library, looking back, notes
  if (narrow) { await p.click('[data-action="menu"]'); await p.waitForTimeout(250); }
  await p.click('[data-testid="cast-nav"] button');
  const castRows = await visible(p, '[data-testid="feed-card"]');
  await shot(p, "09-cast", L, size, ["VS Code", t("ui.feed.in_episodes", { count: castRows }), [castRows >= 2, "the cast member's episodes"]]);
  await nav("library");
  await shot(p, "10-library", L, size, [t("ui.nav.library"), t("ui.feed.library_lede"), [await visible(p, '[data-testid="feed-card"]') === 2, "2 starred"]]);
  await nav("lookback");
  await p.waitForSelector('[data-testid="shelf"] .moment');
  await shot(p, "11-looking-back", L, size, [t("ui.app.lookback"), t("ui.lookback.proud"), t("ui.lookback.periods"), t("ui.lookback.export"), [await visible(p, '[data-testid="shelf"] .moment') === 2, "2 proud moments"]]);
  // 0.11 Stats: the written day first, then the numbers; Week; the expected words come from
  // the demo answers (tools/stats_demo.py, simulated days)
  const SD = (kind) => JSON.parse(readFileSync(join(ROOT, "app/public/demo/stats", `${kind}.2026-11-29.${L}.json`), "utf-8"));
  await nav("stats");
  await p.waitForSelector('[data-testid="stats-tiles"]');
  const sd = SD("day");
  // 0.14 real icons (the browser demo's simulated ones, app/src/lib/icons-sim.ts); Windows Terminal has none: its letter tile stays
  await p.waitForSelector('[data-testid="stats-apps"] img[data-icon]');
  await shot(p, "11b-stats-today", L, size, [t("ui.stats.title"), t("ui.stats.period.day"), sd.story.paragraph[1], sd.story.callouts[0].text, t("ui.stats.chapter.night"),
    t("ui.stats.apps"), t("ui.stats.categories"), [await visible(p, '[data-testid="stats-chart"] > *') === 24, "24 hourly bars"],
    [await p.getAttribute('[data-nav="stats"]', "aria-current") === "true", "Stats is the current page"],
    [await visible(p, '[data-testid="stats-apps"] img[data-icon]') >= 5, "apps show their icons"],
    [await visible(p, '[data-app="Windows Terminal"] span.mono') === 1, "an app without an icon keeps its letter tile"]]);
  await p.click('[data-period="week"]');
  await p.waitForFunction(() => document.querySelectorAll('[data-testid="stats-chart"] > *').length === 7);
  const sw = SD("week");
  await shot(p, "11c-stats-week", L, size, [t("ui.stats.period.week"), sw.story.paragraph[1], sw.story.callouts[0].text, t("ui.stats.sites"), sw.summary.sites[0].domain]);
  await nav("notes");
  await p.waitForSelector('[data-testid="notes-item"]');
  await shot(p, "12-notes", L, size, [t("ui.nav.notes"), t("ui.notespage.lede"), [await visible(p, '[data-testid="notes-item"]') === 3, "3 notes"], "Tomorrow I will write the runbook."]);
  await p.click('[data-action="record"]');
  await shot(p, "13-record-note", L, size, [t("ui.app.note_title")]);

  // settings: every tab
  const TABS = { profile: ["ui.settings.profile.name", "ui.settings.row.jokes"], storytellers: ["ui.settings.day.voice", "ui.souls.new", "Mbak Senja"], privacy: ["ui.settings.privacy.apps", "ui.settings.row.leaves"],
    capture: ["ui.settings.shots.legend", "ui.settings.voice.legend", "ui.settings.row.meetings"], music: ["ui.music.legend", "ui.music.pc", "ui.music.phone", "ui.music.counts_music", "ui.music.show_story"], phone: [`[fieldset]${T(L, "ui.phone.legend")}`, `[fieldset]${T(L, "ui.relay.legend")}`, "ui.relay.title", "ui.relay.connect"], ai: ["ui.storyteller.provider.ollama", "ui.storyteller.test"],
    storage: ["ui.storage.folder", "ui.storage.keep", "ui.storage.shots_chosen"],
    app: ["ui.language.app", "ui.settings.row.theme", "ui.settings.app.autostart"], advanced: ["ui.settings.folders", "ui.settings.row.toml_only", "ui.health.title"] };
  await nav("settings");
  await p.waitForSelector('[data-stab="profile"]');
  let n = 14;
  for (const [tab, keys] of Object.entries(TABS)) {
    await p.click(`[data-stab="${tab}"]`);
    await shot(p, `${n++}-settings-${tab}`, L, size, [t("ui.app.settings"), t(`ui.settings.tab.${tab}`), ...(await Promise.all(keys.map(async (k) => (k.startsWith("[fieldset]") ? [await visible(p, `fieldset[aria-label="${k.slice(10)}"]`) === 1, `the ${k.slice(10)} section`] : k.includes(".") ? t(k) : k)))),
      [await p.getAttribute(`[data-stab="${tab}"]`, "aria-selected") === "true", `${tab} tab selected`], ...(narrow ? [] : [t("ui.settings.help"), t("ui.settings.how_title")])]);
  }
  // a sub-page (side panel) and the soul editor (placeholders read as examples)
  await p.click('[data-stab="privacy"]');
  await p.click('details[data-sub="pv-doms"] > summary');
  await shot(p, `${n++}-settings-subpage`, L, size, [t("ui.settings.privacy.domains"), t("ui.settings.done"), [await visible(p, "#pv-doms") === 1, "the list is shown"], [await panelFontOk(p), "the side panel uses the interface font"]]);
  await p.click('details[data-sub="pv-doms"] [data-action="sub-done"]');
  // 0.10.1 pickers: search "chr", pick Chrome (Enter), add a custom pattern; a phone app badge;
  // the row counts the choices; a website picker with a custom wildcard
  await p.click('details[data-sub="pv-apps"] > summary');
  await p.waitForSelector('#pv-apps-list [data-key="Code.exe"]');
  await p.waitForSelector('#pv-apps-list [data-key="Code.exe"] img[data-icon]');
  const week = t("ui.picker.week", { time: t("meta.duration.short.hm", { h: 2, m: 10 }) });
  await shot(p, `${n++}-settings-picker`, L, size, [t("ui.settings.privacy.apps"), t("ui.picker.none"), t("ui.picker.hint_apps"), "Google Chrome", week, t("ui.picker.phone"),
    [await visible(p, "#pv-apps") === 1, "the search box is shown"], [await panelFontOk(p), "the side panel uses the interface font"],
    [await visible(p, '#pv-apps-list [data-key="com.instagram.android"] img[data-icon]') === 1, "a phone app shows its icon"]]);
  await p.fill("#pv-apps", "chr");
  await p.waitForFunction(() => document.querySelectorAll("#pv-apps-list [data-key]").length === 1);
  await shot(p, `${n++}-settings-picker-search`, L, size, ["Google Chrome", week, t("ui.picker.add_custom", { value: "chr.exe" }),
    [await p.getAttribute("#pv-apps", "aria-activedescendant") === "pv-apps-list-0", "the first result is active"]]);
  await p.keyboard.press("Enter");
  await p.waitForSelector('[data-chip="chrome.exe"]');
  await p.keyboard.press("Escape"); // clears the search, the panel stays open
  await p.fill("#pv-apps", "KeePass*.exe");
  await p.keyboard.press("Enter");
  await p.waitForSelector('[data-chip="KeePass*.exe"]');
  await shot(p, `${n++}-settings-picker-chosen`, L, size, [t("ui.picker.pattern", { count: 1 }), [await visible(p, 'details[data-sub="pv-apps"] .sheet') === 1, "Esc cleared the search, the panel is open"],
    [await p.getAttribute('#pv-apps-list [data-key="chrome.exe"]', "aria-selected") === "true", "Chrome is checked"], [await p.inputValue("#pv-apps") === "", "the search is cleared"]]);
  await p.click('details[data-sub="pv-apps"] [data-action="sub-done"]');
  await p.waitForFunction((x) => document.querySelector('details[data-sub="pv-apps"] .vt')?.textContent === x, t("ui.settings.items", { count: 2 }));
  await p.click('details[data-sub="pv-doms"] > summary');
  await p.fill("#pv-doms", "*.bank.example");
  await p.keyboard.press("Enter");
  await p.waitForSelector('[data-chip="*.bank.example"]');
  await p.fill("#pv-doms", "git");
  await shot(p, `${n++}-settings-picker-sites`, L, size, ["github.com", t("ui.picker.visits_week", { count: 61 }), t("ui.picker.pattern", { count: 0 }), t("ui.picker.hint_sites"), [!(await visible(p, "#pv-doms-list [data-custom]")), "no custom entry for half-typed text"]]);
  await p.focus("#pv-doms"); // a full-page screenshot takes the focus away
  await p.keyboard.press("Escape");
  await p.waitForFunction(() => document.getElementById("pv-doms").value === "" && document.querySelector('details[data-sub="pv-doms"]').open);
  await p.click('details[data-sub="pv-doms"] [data-action="sub-done"]');
  await p.waitForSelector('[data-testid="savebar"]');
  // 0.9 + #13: Write like me, a side panel in Storytellers
  await p.click('[data-stab="storytellers"]');
  await p.click('details[data-sub="my-style"] > summary');
  await p.waitForSelector('[data-testid="my-style"]');
  await shot(p, `${n++}-settings-write-like-me`, L, size, [t("ui.style.title"), t("ui.style.label"), t("ui.style.save"), t("ui.settings.day.register"),
    [await visible(p, "#style-text") === 1, "the sample box is shown"], [(await p.getAttribute("#style-text", "placeholder")).startsWith(L === "id" ? "mis. " : "e.g. "), "the placeholder reads as an example"], [await panelFontOk(p), "the side panel uses the interface font"]]);
  await p.click('details[data-sub="my-style"] [data-action="sub-done"]');
  await p.click('[data-stab="storytellers"]');
  await p.click('[data-action="new-soul"]');
  const ph = await p.getAttribute("#soul-name", "placeholder");
  await shot(p, `${n++}-settings-soul-editor`, L, size, [t("ui.souls.new_title"), t("ui.settings.required"), [ph.startsWith(L === "id" ? "mis. " : "e.g. "), `placeholder reads as an example (${ph})`]]);
  await p.keyboard.press("Escape");
  await p.click(`.soulsheet [aria-label="${t("ui.common.back")}"]`);
  // a value the pipeline refuses: named with its tab, jump there
  await p.click('[data-stab="capture"]');
  await p.fill("#d-tz", "Mars/Olympus");
  await p.click('[data-stab="profile"]');
  await p.waitForSelector('[data-testid="save-errors"]');
  const summary = await p.textContent('[data-testid="save-errors"]');
  await shot(p, `${n++}-settings-invalid`, L, size, [[summary.includes(`${t("ui.settings.tab.capture")} › ${t("ui.settings.day.tz")}`), "the problem names its tab and field"]]);
  await p.click(`[data-testid="save-errors"] button`);
  await p.waitForTimeout(300);
  await shot(p, `${n++}-settings-jump`, L, size, [[await p.getAttribute('[data-stab="capture"]', "aria-selected") === "true", "jumped to the Capture tab"],
    [await p.evaluate(() => document.activeElement?.id) === "d-tz", "the field has the focus"], [await p.getAttribute("#d-tz", "aria-invalid") === "true", "the field is marked invalid"]]);
  await p.fill("#d-tz", "+07:00");
  await p.click('[data-action="save-settings"]');
  await p.waitForFunction(() => !document.querySelector('[data-testid="save-errors"]'));
  await shot(p, `${n++}-settings-saved`, L, size, [t("ui.settings.saved")]);
  await nav("health");
  await p.waitForSelector("ul.checks li.check");
  await shot(p, `${n++}-health`, L, size, [t("ui.health.title")]);
  await p.close();

  // 0.10 updates: the banner and Settings › App › Updates in every state (the browser
  // stand-in, `?update=<state>`, app/src/lib/updates.ts)
  const upd = async (state, fn) => {
    const u = await page(ctx, `${base}/?configured&update=${state}`);
    await u.waitForSelector('[data-testid="feed-card"]');
    await fn(u);
    await u.close();
  };
  const toUpdates = async (u) => {
    if (narrow) { await u.click('[data-action="menu"]'); await u.waitForTimeout(250); }
    await u.click('.side [data-nav="settings"]');
    await u.click('[data-stab="app"]');
    await u.waitForSelector('[data-testid="updates"]');
    await u.evaluate(() => document.querySelector('[data-testid="updates"]').scrollIntoView({ block: "start" }));
  };
  await upd("available", async (u) => {
    await shot(u, `${n++}-update-banner`, L, size, [t("ui.updates.ready", { version: "0.10.1" }), t("ui.updates.whats_new"), t("ui.updates.install"), t("ui.updates.later")]);
    await u.click('[data-action="update-notes"]');
    await shot(u, `${n++}-update-whats-new`, L, size, [t("ui.updates.notes_title", { version: "0.10.1" }), t("ui.updates.keeps"), [await visible(u, '[data-testid="update-notes"] li') === 3, "3 notes"],
      [!(await u.textContent('[data-testid="update-notes"]')).includes("*"), "no Markdown asterisks in the notes"],
      [await visible(u, '[data-testid="update-notes"] li b') === 1 && await visible(u, '[data-testid="update-notes"] li i') === 1, "bold and italic rendered"]]);
    await toUpdates(u);
    await shot(u, `${n++}-settings-updates-available`, L, size, [t("ui.updates.title"), t("ui.updates.privacy"), t("ui.updates.auto"), t("ui.updates.channel"), t("ui.updates.check_now"),
      t("ui.updates.version", { version: "0.10.0" }), [await u.isChecked("#u-auto"), "automatic checks on by default"], [await u.inputValue("#u-channel") === "preview", "Preview channel by default"]]);
    await u.click('[data-action="update-later"]');
    await shot(u, `${n++}-update-later`, L, size, [[!(await visible(u, '[data-testid="update-banner"]')), "Later hides the banner"]]);
  });
  await upd("downloading", async (u) => shot(u, `${n++}-update-downloading`, L, size, [t("ui.updates.downloading", { version: "0.10.1" }), "43%", [await visible(u, '[role="progressbar"]') === 1, "a progress bar"]]));
  await upd("waiting", (u) => shot(u, `${n++}-update-waiting-build`, L, size, [t("ui.updates.waiting_build")]));
  await upd("installing", (u) => shot(u, `${n++}-update-installing`, L, size, [t("ui.updates.installing", { version: "0.10.1" })]));
  await upd("error-signature", (u) => shot(u, `${n++}-update-bad-signature`, L, size, [t("ui.updates.err.signature")]));
  await upd("uptodate", async (u) => {
    await toUpdates(u);
    await shot(u, `${n++}-settings-updates-uptodate`, L, size, [t("ui.updates.uptodate", { version: "0.10.0" }), [!(await visible(u, '[data-testid="update-banner"]')), "no banner"]]);
  });
  await upd("off", async (u) => {
    await toUpdates(u);
    await shot(u, `${n++}-settings-updates-off`, L, size, [t("ui.updates.off_note"), t("ui.updates.never_checked"), [!(await u.isChecked("#u-auto")), "automatic checks off"]]);
  });

  // the first-run wizard (no settings file yet)
  const w = await page(ctx, `${base}/`);
  await w.waitForSelector("label.choice");
  await shot(w, `${n++}-wizard`, L, size, [t("ui.storyteller.provider.ollama"), t("ui.storyteller.provider.none")]);
  await w.close();
}

// ------------------------------------------------------------------ phone --
async function phoneScreens(ctx, base, L, size) {
  if (size !== "phone") return;
  const t = (k, p) => T(L, k, p);
  const unpaired = await page(ctx, `${base}/`);
  await unpaired.waitForSelector('[data-screen="pair"]');
  await shot(unpaired, "p01-pair", L, size, [t("phone.pair.title")]);
  await unpaired.close();
  const p = await page(ctx, `${base}/?paired`);
  await p.waitForSelector('[data-testid="feed-card"]');
  await shot(p, "p02-feed", L, size, [t("ui.nav.home"), t("phone.tab.note"), t("phone.tab.settings"), "The Model That Finally Trained",
    [await visible(p, ".tabbar button") === 5, "five bottom tabs (Sync is the icon in the top bar)"],
    [await p.evaluate(() => [...document.querySelectorAll(".tabbar button")].every((b) => b.scrollWidth <= b.clientWidth + 1)), "no tab label is clipped"],
    [await p.evaluate(() => [...document.querySelectorAll(".tabbar button, .topbar button")].every((b) => b.getBoundingClientRect().height >= 44 && b.getBoundingClientRect().width >= 44)), "tabs and top bar buttons are at least 44 px"],
    [await visible(p, '[data-testid="feed-card"]') === 7, "7 rows"], [await visible(p, '[data-testid="thumb"]') === 7, "7 thumbnails"],
    [await p.evaluate(() => [...document.querySelectorAll('[data-testid="thumb"] .big')].every((b) => b.scrollWidth <= b.clientWidth + 1 && b.scrollHeight <= b.clientHeight + 1)), "thumbnail text fits"],
    await captionContrast(p).then((c) => [c.min >= 4.5 && c.small >= 10.5, `thumbnail captions readable (contrast ${c.min}:1 >= 4.5, ${c.small}px)`]),
    [await p.evaluate(() => [...document.querySelectorAll('[data-testid="thumb"] > *')].every((e) => getComputedStyle(e).backgroundColor === "rgba(0, 0, 0, 0)")), "nothing drawn over the thumbnails"]]);
  await p.click('[data-action="menu"]');
  await shot(p, "p03-drawer", L, size, [t("ui.nav.library"), t("ui.nav.cast"), "DESKTOP-PS", "VS Code"]);
  await p.click(".pdrawer .rest");
  await p.click('[data-testid="feed-card"] .cbody');
  await p.waitForSelector('[data-testid="episode"] h1');
  await shot(p, "p04-reader", L, size, ["The Model That Finally Trained", t("phone.add_note"), [!(await visible(p, ".persona")), "no voice switch on the phone"]]);
  await p.evaluate(() => document.querySelector(".chapter")?.scrollIntoView());
  await shot(p, "p05-reader-acts", L, size, [[await p.evaluate(() => [...document.querySelectorAll('[data-testid="polaroid"] .photo')].every((e) => e.scrollWidth <= e.clientWidth + 1)), "card text fits in the polaroids"]]);
  await p.click('[data-action="back"]');
  await p.click('[data-tab="library"]');
  await p.waitForFunction(() => document.querySelectorAll('[data-testid="feed-card"]').length === 2, null, { timeout: 5000 }).catch(() => null);
  await shot(p, "p06-library", L, size, [t("ui.nav.library"), t("phone.library_hint"), [await visible(p, '[data-testid="feed-card"]') === 2, "2 starred"]]);
  // 0.13 Stats from the PC: the desktop page over the pages it exported ("as of", donut, bars, icons)
  const SDP = (kind) => JSON.parse(readFileSync(join(ROOT, "app/public/demo/stats", `${kind}.2026-11-29.${L}.json`), "utf-8"));
  await p.click('[data-tab="stats"]');
  await p.waitForSelector('[data-testid="stats-tiles"]');
  await p.waitForSelector('[data-testid="stats-apps"] img[data-icon]');
  const sdp = SDP("day");
  await shot(p, "p06b-stats", L, size, [t("ui.stats.title"), t("ui.stats.period.day"), sdp.story.paragraph[1], sdp.story.callouts[0].text, t("ui.stats.apps"),
    [await visible(p, '[data-testid="stats-asof"]') === 1, "says when the PC made the numbers"],
    [await visible(p, '[data-testid="stats-chart"] > *') === 24, "24 hourly bars"],
    [await visible(p, '[data-testid="stats-apps"] img[data-icon]') >= 5, "apps show their icons"],
    [await p.getAttribute('[data-tab="stats"]', "aria-current") === "true", "Stats is the current tab"]]);
  await p.click('[data-period="week"]');
  await p.waitForFunction(() => document.querySelectorAll('[data-testid="stats-chart"] > *').length === 7);
  await p.evaluate(() => document.querySelector('[data-testid="stats-categories"]')?.scrollIntoView({ block: "center" }));
  await shot(p, "p06c-stats-week", L, size, [t("ui.stats.period.week"), SDP("week").story.paragraph[1], t("ui.stats.categories"),
    [await visible(p, '[data-testid="stats-categories"] svg circle') >= 3, "the donut is drawn"]]);
  await p.click('[data-tab="note"]');
  await shot(p, "p07-note", L, size, [t("phone.note.title"), t("phone.note.text")]);
  await p.click('[data-tab="sync"]');
  await shot(p, "p08-sync", L, size, [t("phone.tab.sync")]);
  await p.click('[data-tab="settings"]');
  await shot(p, "p09-settings", L, size, [t("ui.app.settings"), t("phone.settings.sec_general"), t("phone.settings.sec_tracking"), t("phone.settings.sec_notify"), t("phone.settings.sec_updates"), t("phone.settings.sec_about"),
    [await visible(p, "details.sec") === 5, "five Settings sections"], [await visible(p, "details.sec[open]") === 2, "General and Tracking start open"]]);
  await p.evaluate(() => document.querySelectorAll("details.sec").forEach((d) => (d.open = true)));
  await shot(p, "p09b-settings-open", L, size, [t("phone.settings.nudge_time_hint"),
    [await p.evaluate(() => [...document.querySelectorAll('[data-screen="settings"] button, [data-screen="settings"] .toggle, [data-screen="settings"] summary')].every((e) => e.getBoundingClientRect().height >= 44)), "Settings buttons, switches and section headers are at least 44 px"]]);
  await p.evaluate(() => document.querySelector('[data-testid="phone-updates"]').scrollIntoView({ block: "start" }));
  await shot(p, "p10-settings-updates", L, size, [t("phone.updates.title"), t("phone.updates.auto"), t("phone.updates.privacy"), t("phone.updates.check_now"), [await p.isChecked("#upd-auto"), "automatic checks on"]]);
  await p.close();

  // 0.9 updates on the phone, every state (`?update=<state>`, mobile/src/lib/updates.ts)
  const pu = async (state, name, checks, settings = false) => {
    const q = await page(ctx, `${base}/?paired&update=${state}`);
    await q.waitForSelector('[data-testid="feed-card"]');
    if (settings) {
      await q.click('[data-tab="settings"]');
      await q.evaluate(() => document.querySelectorAll("details.sec").forEach((d) => (d.open = true)));
      await q.evaluate(() => document.querySelector('[data-testid="phone-updates"]').scrollIntoView({ block: "start" }));
    }
    await shot(q, name, L, size, await checks(q));
    await q.close();
  };
  await pu("available", "p11-update-banner", async (q) => {
    await q.click('[data-action="update-notes"]');
    const notes = await q.textContent('[data-testid="update-notes"]');
    return [t("phone.updates.available", { version: "0.9.1" }), t("phone.updates.download"), t("phone.updates.later"), t("phone.updates.keeps"),
      [!notes.includes("*"), "no Markdown asterisks in the notes"], [await visible(q, '[data-testid="update-notes"] li b') === 1, "bold rendered"]];
  });
  await pu("downloading", "p12-update-downloading", async () => [t("phone.updates.downloading", { percent: 40 })]);
  await pu("verifying", "p13-update-verifying", async () => [t("phone.updates.verifying")]);
  await pu("permission", "p14-update-unknown-apps", async () => [t("phone.updates.unknown_title"), t("phone.updates.unknown_open"), t("phone.updates.verified")]);
  await pu("confirm", "p15-update-android-confirms", async () => [t("phone.updates.install_prompt")]);
  await pu("error-hash", "p16-update-bad-hash", async () => [t("phone.updates.err.hash")]);
  await pu("error-signer", "p17-update-bad-signer", async () => [t("phone.updates.err.signer")]);
  await pu("available", "p18-settings-update-available", async () => [t("phone.updates.available", { version: "0.9.1" }), t("phone.updates.download")], true);
  await pu("uptodate", "p19-settings-update-uptodate", async () => [t("phone.updates.uptodate", { version: "0.9.0" })], true);
}

run()
  .then(() => {
    writeFileSync(join(OUT, "results.json"), JSON.stringify({ failures, screens: results }, null, 1));
    console.log(`${results.length} screenshots in ${OUT}, ${failures} failed check(s)`);
    process.exit(failures ? 1 : 0);
  })
  .catch((e) => {
    console.error(e);
    writeFileSync(join(OUT, "results.json"), JSON.stringify({ failures: failures + 1, error: String(e), screens: results }, null, 1));
    process.exit(1);
  });
