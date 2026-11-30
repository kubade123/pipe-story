<script lang="ts">
  import { onMount } from "svelte";
  import EpisodeView from "./lib/Episode.svelte";
  import DayView from "./lib/DayView.svelte";
  import { modeRegenerate, modeShow } from "./lib/modes/api";
  import type { ModeId } from "./lib/modes/types";
  import Health from "./lib/Health.svelte";
  import Settings from "./lib/Settings.svelte";
  import Commentary from "./lib/Commentary.svelte";
  import LookBack from "./lib/LookBack.svelte";
  import Wizard from "./lib/Wizard.svelte";
  import { applyAppSettings, configShow, getEpisode, initialDate, listEpisodes, notesList, onAppEvent, regenerate, setNativeLanguage, soulList } from "./lib/api";
  import { resolve, setLang, t } from "./lib/i18n.svelte";
  import { shortDate } from "./lib/text";
  import type { ConfigShow } from "./lib/settings-types";
  import type { Episode, IndexEntry, Soul, Voice } from "./lib/types";

  type Theme = "system" | "light" | "dark";
  type View = "episodes" | "health" | "settings" | "setup" | "note" | "lookback";

  let view: View = $state("episodes");
  let setupInfo: ConfigShow | null = $state(null);

  let episodes: IndexEntry[] = $state([]);
  let current: Episode | null = $state(null);
  let selected: string | null = $state(null);
  let loading = $state(true);
  let busyVoice: Voice | null = $state(null);
  let error: string | null = $state(null);
  let theme: Theme = $state("system");
  let noteDate: string | null = $state(null);
  let progress: HTMLElement | undefined = $state();
  let souls: Soul[] = $state([]);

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
    await loadSouls();
    if (cfg) showBalance = cfg.values.modes?.show_balance !== false;

  }

  // M7: the tab a day is read in (kept while moving between days); Balance can be hidden in Settings
  let mode: ModeId = $state("story");
  let showBalance = $state(true);
  const MODES = $derived<ModeId[]>(["story", "data", "portfolio", "learner", ...(showBalance ? (["balance"] as ModeId[]) : [])]);

  function applyTheme(t: Theme) {
    theme = t;
    if (t === "system") delete document.documentElement.dataset.theme;
    else document.documentElement.dataset.theme = t;
    try { localStorage.setItem("pipestory.theme", t); } catch { /* storage may be unavailable */ }
  }
  const nextTheme: Record<Theme, Theme> = { system: "light", light: "dark", dark: "system" };

  async function open(date: string) {
    selected = date;
    error = null;
    try {
      current = await getEpisode(date);
      scrollTo({ top: 0 });
    } catch (e) {
      current = null;
      error = String(e);
    }
  }

  async function refresh() {
    episodes = await listEpisodes().catch(() => []);
  }

  // newest first: the previous episode is the next entry in the list
  const pos = $derived(episodes.findIndex((e) => e.story_date === selected));
  const prevEp = $derived(pos >= 0 ? (episodes[pos + 1] ?? null) : null);
  const nextEp = $derived(pos > 0 ? (episodes[pos - 1] ?? null) : null);

  /** From the tray, a toast click (second launch) or the morning build. */
  async function navigate(target: string) {
    if (target === "settings" || target === "health") {
      view = target;
      return;
    }
    if (target.startsWith("note:")) {
      // the tray's "Record a note": today's story day (the pipeline knows the day start and zone)
      noteDate = (await notesList("today").catch(() => null))?.date ?? null;
      view = "note";
      return;
    }
    if (!target.startsWith("episode:")) return;
    await refresh();
    const want = target.slice(8);
    const date = want === "latest" || want === "today" ? episodes[0]?.story_date : want;
    view = "episodes";
    if (date) await open(date);
  }

  async function onvoice(voice: Voice) {
    if (!current) return;
    busyVoice = voice;
    error = null;
    try {
      current = await regenerate(current.story_date, voice);
      await refresh();
    } catch (e) {
      error = t("ui.episode.switch_failed", { error: String(e) });
    } finally {
      busyVoice = null;
    }
  }

  onMount(() => {
    let saved: Theme = "system";
    try { saved = (localStorage.getItem("pipestory.theme") as Theme) || "system"; } catch { /* ignore */ }
    applyTheme(saved);
    try { setLang(localStorage.getItem("pipestory.lang") || resolve("auto")); } catch { setLang(resolve("auto")); }
    (async () => {
      // first run: no settings saved yet -> setup wizard
      try {
        const cfg = await configShow();
        applyLanguage(cfg.values.language?.app);
        if (!cfg.exists) {
          setupInfo = cfg;
          view = "setup";
        }
        showBalance = cfg.values.modes?.show_balance !== false;
      } catch {
        /* the episode view still works */
      }
      loadSouls();
      await refresh();
      const want = await initialDate().catch(() => null);
      const date = want && episodes.some((e) => e.story_date === want) ? want : episodes[0]?.story_date;
      if (date) await open(date);
      if (want === "health" && view !== "setup") view = "health";
      loading = false;
    })();
    const unlisten = [
      onAppEvent<{ view: string }>("navigate", (p) => navigate(p.view)),
      onAppEvent("souls-changed", () => loadSouls()),
      onAppEvent<{ action: string }>("morning", async (p) => {
        if (p.action !== "built") return;
        await refresh();
        if (!current && episodes[0]) await open(episodes[0].story_date);
      }),
    ];
    const onScroll = () => {
      const d = document.documentElement, max = d.scrollHeight - innerHeight;
      if (progress) progress.style.transform = `scaleX(${max > 0 ? scrollY / max : 0})`;
    };
    addEventListener("scroll", onScroll, { passive: true });
    return () => {
      removeEventListener("scroll", onScroll);
      unlisten.forEach((u) => u.then((f) => f()));
    };
  });
</script>

<div class="bar gutter">
  <div class="bar-in">
    <div class="logo">Pipe<span>Story</span></div>
    {#if view !== "setup"}
    <nav class="tabs" aria-label={t("ui.app.sections")}>
      <button type="button" class="pill" data-nav="episodes" aria-current={view === "episodes"} onclick={() => (view = "episodes")}>{t("ui.app.episodes")}</button>
      <button type="button" class="pill" data-nav="lookback" aria-current={view === "lookback"} onclick={() => (view = "lookback")}>{t("ui.app.lookback")}</button>
      <button type="button" class="pill" data-nav="health" aria-current={view === "health"} onclick={() => (view = "health")}>{t("ui.app.health")}</button>
      <button type="button" class="pill" data-nav="settings" aria-current={view === "settings"} onclick={() => (view = "settings")}>{t("ui.app.settings")}</button>
    </nav>
    {/if}
    {#if view === "episodes"}
    <nav class="daynav" aria-label={t("ui.app.episodes_newest")}>
      {#each episodes as e (e.story_date)}
        <button type="button" class="pill" aria-current={e.story_date === selected} title={e.title} onclick={() => open(e.story_date)}>
          {t("ui.app.ep_short", { n: e.episode_no, date: shortDate(e.story_date) })}
        </button>
      {/each}
    </nav>
    {/if}
    <button type="button" class="pill" onclick={() => applyTheme(nextTheme[theme])} aria-label={t("ui.app.theme_label", { theme: t(`ui.app.theme_${theme}`) })}>
      {theme === "system" ? `◐ ${t("ui.app.theme_system")}` : theme === "light" ? `☀ ${t("ui.app.theme_light")}` : `☾ ${t("ui.app.theme_dark")}`}
    </button>
  </div>
  <div class="progress" bind:this={progress}></div>
</div>

<main class="gutter">
  {#if view === "setup"}
    <Wizard initial={setupInfo} onlanguage={applyLanguage} ondone={() => { view = "health"; settingsSaved(); }} />
  {:else if view === "lookback"}
    <LookBack newest={episodes[0]?.story_date ?? null} oldest={episodes[episodes.length - 1]?.story_date ?? null}
      onopen={async (d) => { await refresh(); view = "episodes"; await open(d); }} />
  {:else if view === "note"}
    <section class="col page" aria-label={t("ui.app.note_title")}>
      <h1 class="page-title">{t("ui.app.note_title")}</h1>
      <p class="dek">{noteDate ? t("ui.app.note_dek", { date: noteDate }) : ""}</p>
      {#if noteDate}{#key noteDate}<Commentary date={noteDate} />{/key}{/if}
    </section>
  {:else if view === "health"}
    <Health onepisode={async (d) => { await refresh(); const date = d ?? episodes[0]?.story_date; if (date) { await open(date); view = "episodes"; } }} />
  {:else if view === "settings"}
    <Settings onsaved={settingsSaved} />
  {:else if current}
    {@const ep = current}
    <DayView date={ep.story_date} bind:mode modes={MODES} load={modeShow} regenerate={modeRegenerate}>
      {#snippet story()}
        {#key `${ep.story_date}/${ep.voice}/${ep.generated_at}`}
          <EpisodeView episode={ep} {busyVoice} {error} {onvoice} {souls} prev={prevEp} next={nextEp} onnav={open} onphotoremoved={() => current && open(current.story_date)} />
        {/key}
      {/snippet}
    </DayView>
  {:else if loading}
    <p class="empty" role="status">{t("ui.app.loading")}</p>
  {:else}
    <div class="empty col">
      <p>{t("ui.app.no_episodes")}</p>
      <p>{t("ui.app.open_before")}<button type="button" class="linkish" onclick={() => (view = "health")}>{t("ui.app.health")}</button>{t("ui.app.open_after")}</p>
      {#if error}<p class="notice err">{error}</p>{/if}
    </div>
  {/if}
</main>
