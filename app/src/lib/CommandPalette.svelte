<script lang="ts">
  // Ctrl+K: jump to today, an episode, a date or a Settings section, and run the everyday actions
  // (run the episode now, pause 15 min / 1 h, resume, record a note, open the data folder).
  // Everything works with the keyboard only; what you type also searches inside your episodes
  // (the same local search as the top bar).
  import { onMount } from "svelte";
  import Icon from "./Icon.svelte";
  import { openDataFolder, pauseTracking, resumeTracking, runJob, searchAll, type SearchHit } from "./api";
  import { eid } from "./feed";
  import { t } from "./i18n.svelte";
  import { rank, SETTINGS_SECTIONS, type PaletteGroup, type PaletteItem } from "./palette";
  import { shortDate } from "./text";
  import type { IndexEntry } from "./types";

  let { episodes, onclose, onopen, onnav, onsettings, onrecord, onbuilt, onhelp }: {
    episodes: IndexEntry[];
    onclose: () => void;
    onopen: (id: string) => void;
    onnav: (view: "home" | "library" | "lookback" | "stats" | "notes" | "health") => void;
    onsettings: (tab: string) => void;
    onrecord: () => void;
    /** "Run episode now" finished */
    onbuilt: () => void;
    onhelp: () => void;
  } = $props();

  let query = $state("");
  let active = $state(0);
  let hits: SearchHit[] = $state([]);
  let searching = $state(false);
  let input: HTMLInputElement | undefined = $state();
  let list: HTMLElement | undefined = $state();
  let before: Element | null = null;

  /** run, then close (the action's own feedback shows in the page: pause banner, jobs list) */
  const go = (fn: () => unknown) => () => { onclose(); try { Promise.resolve(fn()).catch(() => null); } catch { /* the page shows errors */ } };

  const all = $derived.by<PaletteItem[]>(() => {
    const items: PaletteItem[] = [];
    const add = (group: PaletteGroup, id: string, label: string, run: () => unknown, extra: Partial<PaletteItem> = {}) =>
      items.push({ id, group, label, run: go(run), ...extra });
    const latest = episodes[0];
    if (latest) add("go", "today", t("ui.palette.today"), () => onopen(eid(latest)), { icon: "play", keywords: t("ui.palette.today_kw"), hint: shortDate(latest.story_date) });
    for (const [v, key, icon] of [["home", "ui.nav.home", "home"], ["library", "ui.nav.library", "library"], ["lookback", "ui.app.lookback", "back"],
      ["stats", "ui.nav.stats", "stats"], ["notes", "ui.nav.notes", "note"], ["health", "ui.app.health", "health"]] as const) {
      add("go", `go-${v}`, t(key), () => onnav(v), { icon });
    }
    add("action", "run", t("ui.palette.run"), async () => { await runJob(["run", "--date", "today", "--force"], () => {}); onbuilt(); }, { icon: "sync", keywords: t("ui.palette.run_kw") });
    add("action", "pause15", t("ui.palette.pause15"), () => pauseTracking(15), { icon: "pause", keywords: t("ui.palette.pause_kw") });
    add("action", "pause60", t("ui.palette.pause60"), () => pauseTracking(60), { icon: "pause", keywords: t("ui.palette.pause_kw") });
    add("action", "resume", t("ui.palette.resume"), () => resumeTracking(), { icon: "play", keywords: t("ui.palette.resume_kw") });
    add("action", "note", t("ui.palette.note"), onrecord, { icon: "mic", keywords: t("ui.palette.note_kw") });
    add("action", "folder", t("ui.palette.folder"), () => openDataFolder(), { icon: "doc", keywords: t("ui.palette.folder_kw") });
    add("action", "shortcuts", t("ui.palette.shortcuts"), onhelp, { icon: "help", keywords: t("ui.palette.shortcuts_kw"), keys: "?" });
    for (const s of SETTINGS_SECTIONS) {
      add("settings", `set-${s}`, t("ui.palette.settings_to", { name: t(`ui.settings.tab.${s}`) }), () => onsettings(s), { icon: "settings", keywords: t("ui.palette.settings_kw") });
    }
    // typing a date (2026-12-10, or just 12-10) finds its episode: the date is a keyword
    for (const e of episodes) {
      add("episode", `ep-${eid(e)}`, t("ui.palette.ep", { n: e.episode_no, title: e.title }), () => onopen(eid(e)), { icon: "doc", hint: shortDate(e.story_date), keywords: `${e.story_date} ${e.story_date.slice(5)} ${e.window ?? ""}` });
    }
    return items;
  });

  const shown = $derived.by<PaletteItem[]>(() => {
    const q = query.trim();
    // no query: the commands and the latest few episodes, not the whole library
    const base = q ? all : all.filter((i) => i.group !== "episode" || episodes.slice(0, 5).some((e) => i.id === `ep-${eid(e)}`));
    const found = rank(base, q, q ? 30 : 60);
    const extra: PaletteItem[] = q.length >= 3
      ? hits.slice(0, 6).map((h) => ({
          id: `hit-${h.date}-${h.kind}-${h.snippet.slice(0, 12)}`, group: "hit" as const, icon: "comment",
          label: h.title ? t("ui.palette.ep", { n: h.episode_no ?? "", title: h.title }) : shortDate(h.date), hint: h.snippet,
          run: go(() => onopen(h.date)),
        }))
      : [];
    return [...found, ...extra];
  });

  // the same local search as the top bar, a moment after you stop typing
  let timer: ReturnType<typeof setTimeout> | undefined;
  let seq = 0;
  $effect(() => {
    const q = query.trim();
    clearTimeout(timer);
    hits = [];
    if (q.length < 3) { searching = false; return; }
    const my = ++seq;
    searching = true;
    timer = setTimeout(async () => {
      try {
        const r = await searchAll(q);
        if (my === seq) hits = r;
      } catch { /* the instant matches still show */ }
      if (my === seq) searching = false;
    }, 250);
  });

  $effect(() => { shown; active = Math.min(active, Math.max(0, shown.length - 1)); });
  $effect(() => { query; active = 0; });
  $effect(() => { list?.querySelector(`#pal-opt-${active}`)?.scrollIntoView?.({ block: "nearest" }); });

  const groupLabel = (g: PaletteGroup) => t(`ui.palette.g_${g}`);

  function onkeydown(e: KeyboardEvent) {
    if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); onclose(); }
    else if (e.key === "ArrowDown") { e.preventDefault(); active = shown.length ? (active + 1) % shown.length : 0; }
    else if (e.key === "ArrowUp") { e.preventDefault(); active = shown.length ? (active - 1 + shown.length) % shown.length : 0; }
    else if (e.key === "Home" && e.ctrlKey) { e.preventDefault(); active = 0; }
    else if (e.key === "Enter") { e.preventDefault(); shown[active]?.run(); }
    else if (e.key === "Tab") e.preventDefault(); // the field is the only stop
  }

  onMount(() => {
    before = document.activeElement;
    input?.focus();
    return () => { clearTimeout(timer); if (before instanceof HTMLElement) before.focus?.(); };
  });
</script>

<div class="scrim" role="presentation" onmousedown={onclose}></div>
<div class="palette" role="dialog" aria-modal="true" aria-label={t("ui.palette.title")} tabindex="-1" {onkeydown} data-testid="palette">
  <div class="field">
    <Icon name="search" size="sm" />
    <input bind:this={input} bind:value={query} type="text" role="combobox" aria-expanded="true" aria-controls="pal-list" aria-autocomplete="list"
      aria-activedescendant={shown.length ? `pal-opt-${active}` : undefined} placeholder={t("ui.palette.placeholder")} aria-label={t("ui.palette.title")}
      autocomplete="off" spellcheck="false" data-testid="palette-input" />
  </div>
  <ul id="pal-list" role="listbox" aria-label={t("ui.palette.title")} bind:this={list}>
    {#each shown as it, i (it.id)}
      {#if i === 0 || shown[i - 1].group !== it.group}<li class="grp" role="presentation">{groupLabel(it.group)}</li>{/if}
      <!-- svelte-ignore a11y_click_events_have_key_events (the field handles the keys: aria-activedescendant) -->
      <li id="pal-opt-{i}" role="option" aria-selected={i === active} class:on={i === active} onmousemove={() => (active = i)} onclick={() => it.run()} data-testid="palette-item">
        {#if it.icon}<Icon name={it.icon} size="sm" />{/if}
        <span class="lbl">{it.label}</span>
        {#if it.hint}<span class="hint">{it.hint}</span>{/if}
        {#if it.keys}<kbd>{it.keys}</kbd>{/if}
      </li>
    {:else}
      <li class="none" role="presentation">{searching ? t("ui.palette.searching") : t("ui.palette.empty", { query: query.trim() })}</li>
    {/each}
    {#if searching && shown.length}<li class="none" role="presentation">{t("ui.palette.searching")}</li>{/if}
  </ul>
  <p class="foot">{t("ui.palette.footer")}</p>
</div>

<style>
  .scrim { position: fixed; inset: 0; background: var(--scrim); z-index: 90; }
  .palette { position: fixed; z-index: 91; top: 12vh; left: 50%; transform: translateX(-50%); width: min(640px, calc(100vw - 24px)); max-height: 70vh; display: flex; flex-direction: column;
    background: var(--bg-2); border: 1px solid var(--rule-2); border-radius: 14px; box-shadow: var(--pop); color: var(--ink); overflow: hidden; }
  .field { display: flex; align-items: center; gap: 10px; padding: 12px 16px; border-bottom: 1px solid var(--rule); color: var(--ink-2); }
  input { flex: 1; min-width: 0; border: 0; outline: 0; background: none; color: var(--ink); font: inherit; font-size: 16px; }
  ul { list-style: none; margin: 0; padding: 6px; overflow: auto; flex: 1; }
  .grp { padding: 8px 10px 4px; font-size: 11.5px; text-transform: uppercase; letter-spacing: .08em; color: var(--ink-3); font-weight: 600; }
  [role="option"] { display: flex; align-items: center; gap: 10px; padding: 9px 10px; border-radius: 8px; cursor: pointer; font-size: 14.5px; }
  [role="option"].on { background: var(--accent-soft); outline: 1px solid var(--rail-faint); }
  .lbl { flex: none; max-width: 70%; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .hint { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; color: var(--ink-3); font-size: 13px; }
  kbd { margin-left: auto; font: 600 12px var(--mono); border: 1px solid var(--rule-2); border-radius: 5px; padding: 1px 6px; color: var(--ink-2); }
  .none { padding: 14px 12px; color: var(--ink-3); font-size: 14px; }
  .foot { margin: 0; padding: 8px 16px; border-top: 1px solid var(--rule); font-size: 12.5px; color: var(--ink-3); }
  @media (max-width: 560px) { .palette { top: 6vh; } .foot { display: none; } }
</style>
