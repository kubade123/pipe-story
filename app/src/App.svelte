<script lang="ts">
  // 0.9 shell (docs/mockups/app-redesign.html): a thin top bar (menu, wordmark, search,
  // Record a note, notifications, your menu), a left sidebar (Home, Library, Looking
  // back, Stats (0.11: its own page), Notes, the recurring Cast, Settings, Health, phone status) that becomes
  // a drawer on narrow windows, and the pages.
  import { onMount, tick } from "svelte";
  import EpisodeView from "./lib/Episode.svelte";
  import DayView from "./lib/DayView.svelte";
  import { modeRegenerate, modeShow } from "./lib/modes/api";
  import type { ModeId } from "./lib/modes/types";
  import Health from "./lib/Health.svelte";
  import Home from "./lib/Home.svelte";
  import Icon from "./lib/Icon.svelte";
  import MomentLibrary from "./lib/MomentLibrary.svelte";
  import NotesPage from "./lib/NotesPage.svelte";
  import Reader from "./lib/Reader.svelte";
  import Settings from "./lib/Settings.svelte";
  import Commentary from "./lib/Commentary.svelte";
  import LookBack from "./lib/LookBack.svelte";
  import StatsPage from "./lib/stats/StatsPage.svelte";
  import Wizard from "./lib/Wizard.svelte";
  import MissingFolder from "./lib/MissingFolder.svelte";
  import UpdateBanner from "./lib/UpdateBanner.svelte";
  import PauseBanner from "./lib/PauseBanner.svelte";
  import AutostartAsk from "./lib/AutostartAsk.svelte";
  import CommandPalette from "./lib/CommandPalette.svelte";
  import ShortcutsHelp from "./lib/ShortcutsHelp.svelte";
  import { keyAction } from "./lib/keys";
  import { savedMode, savedScroll, savedSettingsTab, saveMode, saveScroll, saveSettingsTab } from "./lib/remember";
  import { applyQuicknoteSetting, quicknote } from "./lib/quickNoteStore.svelte";
  import { SETTINGS_SECTIONS } from "./lib/palette";
  import Jobs from "./lib/Jobs.svelte";
  import { upd, watchUpdates } from "./lib/update-state.svelte";
  import { updateResume } from "./lib/updates";
  import { applyAppSettings, configShow, dataFolderState, type DataFolderState, getEpisode, initialDate, listEpisodes, notesList, onAppEvent, regenerate, setNativeLanguage, soulList } from "./lib/api";
  import { companionStatus, type CompanionStatus } from "./lib/companion";
  import { onRelayCycle } from "./lib/relay";
  import { startJob } from "./lib/jobsStore.svelte";
  import { castOf, dayEpisodes, eid } from "./lib/feed";
  import DayEpisodes from "./lib/DayEpisodes.svelte";
  import NewEpisode from "./lib/NewEpisode.svelte";
  import { castIcon } from "./lib/icons.svelte";
  import { msg, resolve, setLang, t, tm, type Msg } from "./lib/i18n.svelte";
  import { refreshLibrary } from "./lib/library.svelte";
  import { roleLabel, shortDate } from "./lib/text";
  import { applyTheme, theme, type Theme } from "./lib/theme.svelte";
  import type { ConfigShow } from "./lib/settings-types";
  import type { Episode, IndexEntry, Soul, Voice } from "./lib/types";

  type View = "home" | "library" | "lookback" | "stats" | "notes" | "moments" | "cast" | "search" | "reader" | "health" | "settings" | "setup" | "note" | "missing";

  let view: View = $state("home");
  let missingInfo: DataFolderState | null = $state(null);
  let askAutostart = $state(false); // 0.17: asked once
  let setupInfo: ConfigShow | null = $state(null);
  let settingsTab = $state("");

  let episodes: IndexEntry[] = $state([]);
  let current: Episode | null = $state(null);
  let selected: string | null = $state(null);
  let loading = $state(true);
  let busyVoice: Voice | null = $state(null);
  let busyDeeper = $state(false);
  let error: Msg | string | null = $state(null);
  let noteDate: string | null = $state(null);
  let progress: HTMLElement | undefined = $state();
  let souls: Soul[] = $state([]);
  let castId = $state("");
  let query = $state("");
  let navClosed = $state(false);
  let drawer = $state(false);
  let pop: "" | "bell" | "me" = $state("");
  let phone = $state<CompanionStatus | null>(null);
  let seen = $state("");
  let palette = $state(false); // Ctrl+K
  let help = $state(false); // ?
  let backView: View = "home"; // Esc on an episode goes back to where it was opened from

  // M7: the tab a day is read in (kept while moving between days); Balance can be hidden in Settings
  let mode: ModeId = $state(savedMode(["story", "data", "portfolio", "learner", "balance"] as const, "story")); // remembered
  $effect(() => saveMode(mode));
  let showBalance = $state(true);
  const MODES = $derived<ModeId[]>(["story", "data", "portfolio", "learner", ...(showBalance ? (["balance"] as ModeId[]) : [])]);

  const cast = $derived(castOf(episodes, 6));
  const castAll = $derived(castOf(episodes).length);
  const alerts = $derived(episodes.slice(0, 7).filter((e, i) => i === 0 || e.validation_status === "template"));
  const unread = $derived(!!episodes[0] && eid(episodes[0]) !== seen);
  const lastSync = $derived(phone?.devices.map((d) => d.last_upload_utc).filter(Boolean).sort().at(-1) ?? null);

  /** [language] app from the settings file: "auto" follows Windows. */
  function applyLanguage(pref: string | undefined) {
    const lang = setLang(resolve(pref));
    try { localStorage.setItem("pipestory.lang", lang); } catch { /* storage may be unavailable */ }
    setNativeLanguage(lang);
  }

  async function loadSouls() {
    souls = (await soulList().catch(() => null))?.souls ?? souls;
  }

  async function settingsSaved() {
    applyAppSettings().catch(() => null);
    const cfg = await configShow().catch(() => null);
    if (cfg) applyLanguage(cfg.values.language?.app);
    if (cfg) showBalance = cfg.values.modes?.show_balance !== false;
    if (cfg) applyQuicknoteSetting(cfg.values.quicknote);
    await loadSouls();
  }

  /** where you are on an episode, kept for when you come back (this session) */
  function rememberScroll() {
    if (view === "reader" && selected) saveScroll(selected, scrollY);
  }

  function go(v: View) {
    rememberScroll();
    view = v;
    drawer = false;
    pop = "";
    scrollTo({ top: 0 });
  }

  async function open(date: string) {
    rememberScroll();
    if (view !== "reader") backView = view;
    selected = date;
    error = null;
    drawer = false;
    try {
      current = await getEpisode(date);
      view = "reader";
      // back to where you stopped reading this episode (the page may still be growing: look again once)
      const y = savedScroll(date);
      scrollTo({ top: y });
      if (y) tick().then(() => requestAnimationFrame(() => setTimeout(() => { if (selected === date && Math.abs(scrollY - y) > 8) scrollTo({ top: y }); }, 150)));
    } catch (e) {
      current = null;
      error = String(e);
    }
  }

  /** "Build new episode" finished: the new episode opens. */
  async function built(id: string) {
    await refresh();
    mode = "story";
    await open(id);
  }

  async function refresh() {
    episodes = await listEpisodes().catch(() => []);
    refreshLibrary().catch(() => null);
  }

  async function openNote() {
    noteDate = (await notesList("today").catch(() => null))?.date ?? null;
    go("note");
  }

  function openSettings(tab = "") {
    settingsTab = tab || savedSettingsTab(SETTINGS_SECTIONS); // the section you used last
    go("settings");
  }

  function openCast(id: string) {
    castId = id;
    go("cast");
  }

  /** typing only opens the results after a pause (never after 2 letters); Enter opens them at once */
  let searchTimer: ReturnType<typeof setTimeout> | undefined;
  function searchSoon() {
    clearTimeout(searchTimer);
    if (query.trim().length < 3) return;
    searchTimer = setTimeout(() => { if (query.trim().length >= 3) view = "search"; }, 700);
  }

  function search(e: Event) {
    clearTimeout(searchTimer);
    e.preventDefault();
    if (!query.trim()) return;
    go("search");
  }

  function markSeen() {
    seen = episodes[0] ? eid(episodes[0]) : seen;
    try { localStorage.setItem("pipestory.seen", seen); } catch { /* ignore */ }
  }

  // newest first: the previous episode is the next entry in the list
  const pos = $derived(episodes.findIndex((e) => eid(e) === selected));
  const prevEp = $derived(pos >= 0 ? (episodes[pos + 1] ?? null) : null);
  const nextEp = $derived(pos > 0 ? (episodes[pos - 1] ?? null) : null);

  /** What is open, as a page an update restart can reopen (updates.rs valid_page). */
  function currentPage(): string {
    if (view === "reader" && selected) return `episode:${selected}`;
    if (view === "settings") return `settings:${settingsTab || "profile"}`;
    return ["home", "library", "lookback", "stats", "notes", "moments", "health"].includes(view) ? view : "home";
  }

  /** From the tray, a toast click (second launch), the morning build or an update restart. */
  async function navigate(target: string) {
    if (target === "settings" || target === "health") {
      go(target);
      return;
    }
    if (target === "update") {
      openSettings("app");
      return;
    }
    if (target.startsWith("settings:")) {
      openSettings(target.slice(9));
      return;
    }
    if (["home", "library", "lookback", "stats", "notes", "moments"].includes(target)) {
      go(target as View);
      return;
    }
    if (target.startsWith("note:")) {
      // the tray's "Record a note": today's story day (the pipeline knows the day start and zone)
      await openNote();
      return;
    }
    if (!target.startsWith("episode:")) return;
    await refresh();
    const want = target.slice(8);
    const date = want === "latest" || want === "today" ? (episodes[0] ? eid(episodes[0]) : undefined) : want;
    if (date) await open(date);
  }

  async function onvoice(voice: Voice, depth: "standard" | "deep" = "standard") {
    if (!current) return;
    busyVoice = voice;
    busyDeeper = depth === "deep";
    error = null;
    try {
      current = await regenerate(current.episode_id ?? current.story_date, voice, depth);
      await refresh();
    } catch (e) {
      error = msg("ui.episode.switch_failed", { error: String(e) });
    } finally {
      busyVoice = null;
      busyDeeper = false;
    }
  }

  const themeLabel = (x: Theme) => t(`ui.app.theme_${x}`);
  const nextTheme: Record<Theme, Theme> = { system: "light", light: "dark", dark: "system" };

  onMount(() => {
    let saved: Theme = "system";
    try { saved = (localStorage.getItem("pipestory.theme") as Theme) || "system"; } catch { /* ignore */ }
    applyTheme(saved);
    try { seen = localStorage.getItem("pipestory.seen") ?? ""; } catch { /* ignore */ }
    try { setLang(localStorage.getItem("pipestory.lang") || resolve("auto")); } catch { setLang(resolve("auto")); }
    (async () => {
      // the data folder moved away (drive unplugged): say so; never the first-run wizard
      const df = await dataFolderState().catch(() => null);
      if (df?.missing) {
        missingInfo = df;
        view = "missing";
        loading = false;
        return;
      }
      // first run: no settings saved yet -> setup wizard
      try {
        const cfg = await configShow();
        applyLanguage(cfg.values.language?.app);
        if (!cfg.exists) {
          setupInfo = cfg;
          view = "setup";
        }
        showBalance = cfg.values.modes?.show_balance !== false;
        applyQuicknoteSetting(cfg.values.quicknote);
        askAutostart = cfg.exists && cfg.values.app?.autostart_asked === false;
      } catch {
        /* the episode view still works */
      }
      loadSouls();
      await refresh();
      const want = await initialDate().catch(() => null);
      // after an update restart: back to the page that was open
      const resume = await updateResume();
      if (resume && view !== "setup") await navigate(resume);
      else if (want === "update" && view !== "setup") openSettings("app");
      else if (want === "health" && view !== "setup") view = "health";
      else if (want && view !== "setup" && episodes.some((e) => eid(e) === want)) await open(want);
      loading = false;
      companionStatus().then((s) => (phone = s)).catch(() => null);
    })();
    const stopUpdates = watchUpdates();
    const unlisten = [
      onAppEvent<{ view: string }>("navigate", (p) => navigate(p.view)),
      onAppEvent("souls-changed", () => loadSouls()),
      onAppEvent<{ quicknote_error?: string | null }>("app-settings", (p) => (quicknote.error = p?.quicknote_error ?? "")),
      onAppEvent<{ action: string }>("morning", async (p) => {
        if (p.action !== "built") return;
        await refresh();
      }),
      // relay (docs/RELAY.md §5): an edit from a phone that lost to a newer one is shown on the Jobs page
      onRelayCycle((c) => {
        for (const x of c.conflicts ?? []) {
          const op = x.op.split(".")[0];
          startJob(t(x.reason === "clock_ahead" ? "ui.relay.clock_ahead" : "ui.relay.conflict", { device: x.device, what: t(`ui.relay.op.${["todo", "bet", "rating", "pause"].includes(op) ? op : "todo"}`) })).done();
        }
      }),
    ];
    const onScroll = () => {
      const d = document.documentElement, max = d.scrollHeight - innerHeight;
      if (progress) progress.style.transform = `scaleX(${view === "reader" && max > 0 ? scrollY / max : 0})`;
      if (view === "reader" && !scrollTimer) scrollTimer = setTimeout(() => { scrollTimer = undefined; rememberScroll(); }, 200);
    };
    let scrollTimer: ReturnType<typeof setTimeout> | undefined;
    const onKey = (e: KeyboardEvent) => {
      const a = view === "setup" ? null : keyAction(e, { reader: view === "reader" && !!current, overlay: palette || help });
      const closedSomething = e.key === "Escape" && (drawer || !!pop);
      if (e.key === "Escape") { drawer = false; pop = ""; }
      if (a === "palette") { e.preventDefault(); help = false; palette = !palette; }
      else if (a === "help") { e.preventDefault(); help = true; }
      else if (a === "prev" && prevEp) { e.preventDefault(); open(eid(prevEp)); }
      else if (a === "next" && nextEp) { e.preventDefault(); open(eid(nextEp)); }
      else if (a === "back" && !closedSomething) { e.preventDefault(); go(backView); }
    };
    const onDoc = (e: MouseEvent) => { if (pop && !(e.target as HTMLElement).closest?.(".pop, [data-pop]")) pop = ""; };
    addEventListener("scroll", onScroll, { passive: true });
    addEventListener("keydown", onKey);
    addEventListener("click", onDoc);
    return () => {
      removeEventListener("scroll", onScroll);
      clearTimeout(scrollTimer);
      removeEventListener("keydown", onKey);
      removeEventListener("click", onDoc);
      unlisten.forEach((u) => u.then((f) => f()));
      stopUpdates();
    };
  });

  const NAV: { id: View; icon: string; key: string; run: () => void }[] = [
    { id: "home", icon: "home", key: "ui.nav.home", run: () => go("home") },
    { id: "library", icon: "library", key: "ui.nav.library", run: () => go("library") },
    { id: "lookback", icon: "back", key: "ui.app.lookback", run: () => go("lookback") },
    { id: "stats", icon: "stats", key: "ui.nav.stats", run: () => go("stats") },
    { id: "notes", icon: "note", key: "ui.nav.notes", run: () => go("notes") },
    { id: "moments", icon: "star", key: "ui.nav.moments", run: () => go("moments") },
  ];
</script>

{#if view === "missing" && missingInfo}
  <header class="topbar"><span class="wordmark">Pipe<span>Story</span></span></header>
  <main class="gutter">
    <MissingFolder info={missingInfo} onfixed={() => location.reload()} />
  </main>
{:else if view === "setup"}
  <header class="topbar"><span class="wordmark">Pipe<span>Story</span></span></header>
  <main class="gutter">
    <Wizard initial={setupInfo} onlanguage={applyLanguage} ondone={() => { view = "health"; askAutostart = true; settingsSaved(); }} />
  </main>
{:else}
<header class="topbar">
  <button type="button" class="iconbtn" data-action="menu" aria-label={t("ui.nav.menu")} aria-expanded={drawer || !navClosed}
    onclick={() => (matchMedia("(max-width: 1040px)").matches ? (drawer = true) : (navClosed = !navClosed))}><Icon name="menu" /></button>
  <button type="button" class="wordmark" onclick={() => go("home")}>Pipe<span>Story</span></button>
  <form class="search" role="search" onsubmit={search}>
    <Icon name="search" size="sm" />
    <input type="search" bind:value={query} placeholder={t("ui.nav.search")} aria-label={t("ui.nav.search")} data-testid="search"
      oninput={searchSoon} />
  </form>
  <span class="grow"></span>
  <button type="button" class="iconbtn" data-action="palette" aria-label={t("ui.palette.open")} title={t("ui.palette.open")} aria-haspopup="dialog" onclick={() => { drawer = false; pop = ""; palette = true; }}><Icon name="command" /></button>
  <button type="button" class="iconbtn only-narrow" data-action="search-open" aria-label={t("ui.nav.search")} onclick={() => { drawer = false; go("search"); }}><Icon name="search" /></button>
  <Jobs />
  <button type="button" class="write" data-action="record" onclick={openNote}><Icon name="mic" size="sm" /><span class="lbl">{t("ui.app.record")}</span></button>
  <button type="button" class="iconbtn" data-pop aria-label={t("ui.nav.notifications")} aria-haspopup="true" aria-expanded={pop === "bell"}
    onclick={() => { pop = pop === "bell" ? "" : "bell"; markSeen(); }}><Icon name="bell" />{#if unread || upd.status?.available}<span class="dot"></span>{/if}</button>
  <button type="button" class="me" data-pop data-action="me" aria-label={t("ui.nav.your_menu")} aria-haspopup="true" aria-expanded={pop === "me"}
    onclick={() => (pop = pop === "me" ? "" : "me")}><Icon name="user" size="sm" /></button>
  {#if pop === "bell"}
    <div class="pop" role="dialog" aria-label={t("ui.nav.notifications")} data-testid="notifications">
      <h3>{t("ui.nav.notifications")}</h3>
      {#if upd.status?.available}
        <button type="button" class="n" data-testid="update-alert" onclick={() => { pop = ""; upd.hidden = false; openSettings("app"); }}>
          <Icon name="sync" size="sm" />
          <span><p>{t("ui.updates.ready", { version: upd.status.available.version })}</p><small>{t("ui.updates.bell_hint")}</small></span>
        </button>
      {/if}
      {#each alerts as e (eid(e))}
        <button type="button" class="n" onclick={() => open(eid(e))}>
          <Icon name={e.validation_status === "template" ? "alert" : "check"} size="sm" />
          <span><p>{e.validation_status === "template" ? t("ui.nav.alert_template", { date: shortDate(e.story_date) }) : t("ui.nav.alert_ready", { n: e.episode_no, title: e.title })}</p><small>{shortDate(e.story_date)}</small></span>
        </button>
      {:else}
        <p class="hint" style="padding: 8px 10px">{t("ui.nav.no_alerts")}</p>
      {/each}
    </div>
  {:else if pop === "me"}
    <div class="pop" role="menu" aria-label={t("ui.nav.your_menu")} data-testid="me-menu">
      <div class="menu">
        <button type="button" role="menuitem" onclick={() => openSettings("profile")}><Icon name="user" size="sm" />{t("ui.settings.tab.profile")}</button>
        <button type="button" role="menuitem" onclick={() => openSettings("storytellers")}><Icon name="comment" size="sm" />{t("ui.settings.tab.storytellers")}</button>
        <button type="button" role="menuitem" onclick={() => openSettings()}><Icon name="settings" size="sm" />{t("ui.app.settings")}</button>
        <button type="button" role="menuitem" data-action="shortcuts" onclick={() => { pop = ""; help = true; }}><Icon name="help" size="sm" />{t("ui.palette.shortcuts")}</button>
        <button type="button" role="menuitem" onclick={() => go("health")}><Icon name="health" size="sm" />{t("ui.health.title")}</button>
        <hr />
        <button type="button" role="menuitem" data-action="theme" onclick={() => applyTheme(nextTheme[theme.value])}><Icon name="sun" size="sm" />{t("ui.app.theme_label", { theme: themeLabel(theme.value) })}</button>
      </div>
    </div>
  {/if}
</header>
<div class="progress" bind:this={progress}></div>

<div class="shell" class:closed={navClosed} class:drawer>
  {#if drawer}<button type="button" class="scrim" aria-label={t("ui.common.close")} onclick={() => (drawer = false)}></button>{/if}
  <nav class="side" aria-label={t("ui.app.sections")}>
    <div class="drawer-head"><span class="wordmark" style="font-size:22px">Pipe<span>Story</span></span>
      <button type="button" class="iconbtn" aria-label={t("ui.common.close")} onclick={() => (drawer = false)}><Icon name="x" /></button></div>
    <div class="nav">
      {#each NAV as n (n.key)}
        <button type="button" data-nav={n.key.split(".").pop()} aria-current={view === n.id} onclick={n.run}>
          <Icon name={n.icon} />{t(n.key)}
          {#if n.id === "home" && episodes.length}<span class="count">{episodes.length}</span>{/if}
        </button>
      {/each}
    </div>
    {#if cast.length}
      <hr />
      <h4>{t("ui.nav.cast")}</h4>
      <div class="castnav" data-testid="cast-nav">
        {#each cast as c (c.cast_id)}
          {@const ic = castIcon(c.cast_id)}
          <button type="button" aria-current={view === "cast" && castId === c.cast_id} onclick={() => openCast(c.cast_id)} title={t("ui.feed.in_episodes", { count: c.episodes })}>
            {#if ic}<img class="tile ico" src={ic} alt="" data-icon />{:else}<span class="tile" style="background:var(--a-{(c.name.length % 8) + 1})">{c.name.replace(/\.(exe|com)$/i, "").slice(0, 2).toUpperCase()}</span>{/if}
            <span class="nmbox"><span class="nm">{c.name}</span><span class="crole">{roleLabel(c.role)}</span></span>{#if c.fresh}<span class="new" aria-label={t("ui.nav.in_latest")} role="img"></span>{/if}
          </button>
        {/each}
        {#if castAll > cast.length}<p class="hint" style="padding: 4px 12px">{t("ui.nav.cast_more", { count: castAll - cast.length })}</p>{/if}
      </div>
    {/if}
    <div class="foot">
      <div class="nav">
        <button type="button" data-nav="settings" aria-current={view === "settings"} onclick={() => openSettings()}><Icon name="settings" />{t("ui.app.settings")}</button>
        <button type="button" data-nav="health" aria-current={view === "health"} onclick={() => go("health")}><Icon name="health" />{t("ui.app.health")}</button>
      </div>
      {#if phone?.enabled}
        <div class="phone-status" data-testid="phone-status">
          <Icon name="phone" size="sm" />
          <div><b>{t("ui.nav.phone")}</b>{#if phone.devices.length}<span class="okdot"></span>{t("ui.nav.phone_synced", { when: lastSync ? lastSync.replace("T", " ").slice(5, 16) : t("ui.common.never") })}{:else}{t("ui.nav.phone_unpaired")}{/if}</div>
        </div>
      {/if}
    </div>
  </nav>

  <main>
    <UpdateBanner page={currentPage} />
    <PauseBanner />
    <AutostartAsk bind:show={askAutostart} />
    {#if view === "lookback"}
      <LookBack newest={episodes[0]?.story_date ?? null} oldest={episodes[episodes.length - 1]?.story_date ?? null}
        onopen={async (d) => { await refresh(); await open(d); }} />
    {:else if view === "stats"}
      <StatsPage onepisode={async (d) => { mode = "story"; await refresh(); await open(d); }} />
    {:else if view === "note"}
      <section class="col page gutter" aria-label={t("ui.app.note_title")}>
        <h1 class="page-title">{t("ui.app.note_title")}</h1>
        <p class="lede">{noteDate ? t("ui.app.note_dek", { date: noteDate }) : ""}</p>
        {#if noteDate}{#key noteDate}<Commentary date={noteDate} />{/key}{/if}
      </section>
    {:else if view === "moments"}
      <MomentLibrary onopen={async (d) => { await refresh(); await open(d); }} />
    {:else if view === "notes"}
      <NotesPage index={episodes} onopen={open} onrecord={openNote} />
    {:else if view === "health"}
      <div class="gutter"><Health onepisode={async (d) => { await refresh(); const date = d ?? episodes[0]?.story_date; if (date) await open(date); }} /></div>
    {:else if view === "settings"}
      <Settings onsaved={settingsSaved} tab={settingsTab} onhealth={() => go("health")} ontab={(x) => { settingsTab = x; saveSettingsTab(x); }} />
    {:else if view === "reader" && current}
      {@const ep = current}
      <div class="col backrow"><button type="button" class="linkish backlink" data-action="reader-back" onclick={() => go(backView)}><span aria-hidden="true">←</span>{t("ui.common.back")}</button></div>
      <Reader episode={ep} index={episodes} onopen={open} oncast={openCast}>
        <DayEpisodes siblings={dayEpisodes(episodes, ep.story_date)} current={ep.episode_id ?? ep.story_date} onopen={open} />
        <DayView date={ep.story_date} bind:mode modes={MODES} load={modeShow} regenerate={modeRegenerate}>
          {#snippet story()}
            {#key `${ep.episode_id ?? ep.story_date}/${ep.voice}/${ep.generated_at}`}
              <EpisodeView episode={ep} {busyVoice} {busyDeeper} error={tm(error) || null} {onvoice} {souls} prev={prevEp} next={nextEp} onnav={open} oncast={openCast} onrecord ownPhotos
                onphotoremoved={() => current && open(current.episode_id ?? current.story_date)} />
            {/key}
          {/snippet}
        </DayView>
      </Reader>
    {:else if view === "library" || view === "cast" || view === "search"}
      {#key `${view}/${castId}`}
        <Home index={episodes} kind={view} {castId} bind:query {loading} onopen={open} onrecord={openNote} onlookback={() => go("lookback")} />
      {/key}
    {:else}
      {#if !loading && !episodes.length}
        <div class="empty col gutter" data-testid="no-episodes">
          <h1 class="sr-only">{t("ui.nav.home")}</h1>
          <p>{t("ui.app.no_episodes")}</p>
          <NewEpisode onbuilt={built} />
          <p>{t("ui.app.open_before")}<button type="button" class="linkish" onclick={() => go("health")}>{t("ui.app.health")}</button>{t("ui.app.open_after")}</p>
          {#if error}<p class="notice err">{tm(error)}</p>{/if}
        </div>
      {:else}
        <Home index={episodes} kind="home" {loading} onopen={open} onbuilt={built} onrecord={openNote} onlookback={() => go("lookback")} />
      {/if}
    {/if}
  </main>
</div>
{#if palette}
  <CommandPalette {episodes} onclose={() => (palette = false)} onopen={open} onnav={(v) => go(v)} onsettings={openSettings} onrecord={openNote} onhelp={() => { palette = false; help = true; }}
    onbuilt={async () => { await refresh(); await navigate("episode:today"); }} />
{/if}
{#if help}<ShortcutsHelp onclose={() => (help = false)} quicknote={quicknote.enabled ? quicknote.hotkey : ""} />{/if}
{/if}
