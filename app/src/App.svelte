<script lang="ts">
  import { onMount } from "svelte";
  import EpisodeView from "./lib/Episode.svelte";
  import Health from "./lib/Health.svelte";
  import Settings from "./lib/Settings.svelte";
  import Commentary from "./lib/Commentary.svelte";
  import LookBack from "./lib/LookBack.svelte";
  import Wizard from "./lib/Wizard.svelte";
  import { applyAppSettings, configShow, getEpisode, initialDate, listEpisodes, notesList, onAppEvent, regenerate } from "./lib/api";
  import { shortDate } from "./lib/text";
  import type { ConfigShow } from "./lib/settings-types";
  import type { Episode, IndexEntry, Voice } from "./lib/types";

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
      error = `Could not switch voice: ${e}`;
    } finally {
      busyVoice = null;
    }
  }

  onMount(() => {
    let saved: Theme = "system";
    try { saved = (localStorage.getItem("pipestory.theme") as Theme) || "system"; } catch { /* ignore */ }
    applyTheme(saved);
    (async () => {
      // first run: no settings saved yet -> setup wizard
      try {
        const cfg = await configShow();
        if (!cfg.exists) {
          setupInfo = cfg;
          view = "setup";
        }
      } catch {
        /* the episode view still works */
      }
      await refresh();
      const want = await initialDate().catch(() => null);
      const date = want && episodes.some((e) => e.story_date === want) ? want : episodes[0]?.story_date;
      if (date) await open(date);
      if (want === "health" && view !== "setup") view = "health";
      loading = false;
    })();
    const unlisten = [
      onAppEvent<{ view: string }>("navigate", (p) => navigate(p.view)),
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
    <nav class="tabs" aria-label="Sections">
      <button type="button" class="pill" aria-current={view === "episodes"} onclick={() => (view = "episodes")}>Episodes</button>
      <button type="button" class="pill" aria-current={view === "lookback"} onclick={() => (view = "lookback")}>Looking back</button>
      <button type="button" class="pill" aria-current={view === "health"} onclick={() => (view = "health")}>Health</button>
      <button type="button" class="pill" aria-current={view === "settings"} onclick={() => (view = "settings")}>Settings</button>
    </nav>
    {/if}
    {#if view === "episodes"}
    <nav class="daynav" aria-label="Episodes, newest first">
      {#each episodes as e (e.story_date)}
        <button type="button" class="pill" aria-current={e.story_date === selected} title={e.title} onclick={() => open(e.story_date)}>
          Ep. {e.episode_no} · {shortDate(e.story_date)}
        </button>
      {/each}
    </nav>
    {/if}
    <button type="button" class="pill" onclick={() => applyTheme(nextTheme[theme])} aria-label="Theme: {theme}. Change theme">
      {theme === "system" ? "◐ Auto" : theme === "light" ? "☀ Light" : "☾ Dark"}
    </button>
  </div>
  <div class="progress" bind:this={progress}></div>
</div>

<main class="gutter">
  {#if view === "setup"}
    <Wizard initial={setupInfo} ondone={() => { view = "health"; applyAppSettings().catch(() => null); }} />
  {:else if view === "lookback"}
    <LookBack newest={episodes[0]?.story_date ?? null} oldest={episodes[episodes.length - 1]?.story_date ?? null}
      onopen={async (d) => { await refresh(); view = "episodes"; await open(d); }} />
  {:else if view === "note"}
    <section class="col page" aria-label="Notes for today">
      <h1 class="page-title">A note for today</h1>
      <p class="dek">{noteDate ? `Story day ${noteDate}. It becomes part of today's episode and the next one.` : ""}</p>
      {#if noteDate}{#key noteDate}<Commentary date={noteDate} />{/key}{/if}
    </section>
  {:else if view === "health"}
    <Health onepisode={async (d) => { await refresh(); const date = d ?? episodes[0]?.story_date; if (date) { await open(date); view = "episodes"; } }} />
  {:else if view === "settings"}
    <Settings onsaved={() => applyAppSettings().catch(() => null)} />
  {:else if current}
    {#key `${current.story_date}/${current.voice}/${current.generated_at}`}
      <EpisodeView episode={current} {busyVoice} {error} {onvoice} prev={prevEp} next={nextEp} onnav={open} onphotoremoved={() => current && open(current.story_date)} />
    {/key}
  {:else if loading}
    <p class="empty" role="status">Loading episodes…</p>
  {:else}
    <div class="empty col">
      <p>No episodes yet.</p>
      <p>Open <button type="button" class="linkish" onclick={() => (view = "health")}>Health</button> and press "Build today's episode".</p>
      {#if error}<p class="notice err">{error}</p>{/if}
    </div>
  {/if}
</main>
