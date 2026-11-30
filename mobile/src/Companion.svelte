<script lang="ts">
  import { onMount } from "svelte";
  import EpisodeView from "$shared/Episode.svelte";
  import DayView from "$shared/DayView.svelte";
  import type { ModeId, ModePage, PageMode } from "$shared/modes/types";
  import type { Episode } from "$shared/types";
  import EpisodeList from "./lib/EpisodeList.svelte";
  import Note from "./lib/Note.svelte";
  import Pair from "./lib/Pair.svelte";
  import PhoneSettings from "./lib/PhoneSettings.svelte";
  import SyncView from "./lib/SyncView.svelte";
  import { applyLanguage, episode as loadEpisode, errText, getState, modes as loadModes, type PhoneState } from "./lib/phone";
  import { t } from "$shared/i18n.svelte";

  type Tab = "episodes" | "note" | "sync" | "settings";
  let st: PhoneState | null = $state(null);
  let tab: Tab = $state("episodes");
  let reading: Episode | null = $state(null);
  let readError = $state("");
  let loadError = $state("");
  let noteDay: string | null = $state(null);
  // M7: the modes the PC has built for the open day, shown read-only as tabs
  let pages: Partial<Record<PageMode, ModePage>> = $state({});
  let mode: ModeId = $state("story");
  const tabs = $derived<ModeId[]>(["story", ...(["data", "portfolio", "learner", "balance"] as PageMode[]).filter((m) => pages[m])]);

  async function refresh() {
    try {
      st = await getState();
      loadError = "";
    } catch (e) {
      loadError = errText(e);
    }
  }

  async function open(date: string) {
    readError = "";
    try {
      reading = await loadEpisode(date);
      mode = "story";
      pages = {};
      scrollTo({ top: 0 });
      loadModes(date).then((r) => { if (reading?.story_date === date) pages = r.modes ?? {}; }).catch(() => (pages = {}));
    } catch (e) {
      readError = errText(e);
    }
  }

  function go(t: Tab) {
    reading = null;
    if (t !== "note") noteDay = null;
    tab = t;
    scrollTo({ top: 0 });
  }

  onMount(() => {
    applyLanguage();
    refresh();
    // back from the Usage Access settings page: show the new state
    const onVis = () => { if (document.visibilityState === "visible") refresh(); };
    document.addEventListener("visibilitychange", onVis);
    return () => document.removeEventListener("visibilitychange", onVis);
  });
</script>

<header class="topbar">
  <div class="logo">Pipe<span>Story</span></div>
  {#if st?.paired}<div class="who">{t("phone.synced_with")}<br />{st.pc_name}</div>{/if}
</header>

{#if loadError}<p class="screen err" role="alert">{loadError}</p>{/if}

{#if st && !st.paired}
  <Pair state={st} onpaired={(s) => { st = s; go("episodes"); }} />
{:else if st}
  {#if reading}
    {@const ep = reading}
    <div data-screen="reader">
      <button type="button" class="btn back" onclick={() => (reading = null)}>← {t("phone.all_episodes")}</button>
      <main class="gutter">
        {#if tabs.length > 1}
          <DayView date={ep.story_date} bind:mode modes={tabs} readonly load={async (_d, m) => pages[m] ?? null}>
            {#snippet story()}<EpisodeView episode={ep} voices={false} />{/snippet}
          </DayView>
        {:else}
          <EpisodeView episode={ep} voices={false} />
        {/if}
      </main>
      <div class="screen"><button type="button" class="btn primary block" onclick={() => { const d = reading?.story_date ?? null; go("note"); noteDay = d; }}>{t("phone.add_note")}</button></div>
    </div>
  {:else if tab === "episodes"}
    <EpisodeList state={st} onopen={open} error={readError} onstate={(s) => (st = s)} />
  {:else if tab === "note"}
    {#key noteDay}<Note state={st} forDay={noteDay} onstate={(s) => (st = s)} />{/key}
  {:else if tab === "sync"}
    <SyncView state={st} onstate={(s) => (st = s)} />
  {:else}
    <PhoneSettings state={st} onstate={(s) => (st = s)} />
  {/if}
  <nav class="tabbar" aria-label={t("ui.app.sections")}>
    <button type="button" data-tab="episodes" aria-current={tab === "episodes" && !reading} onclick={() => go("episodes")}>{t("phone.tab.episodes")}</button>
    <button type="button" data-tab="note" aria-current={tab === "note"} onclick={() => go("note")}>{t("phone.tab.note")}</button>
    <button type="button" data-tab="sync" aria-current={tab === "sync"} onclick={() => go("sync")}>{t("phone.tab.sync")}</button>
    <button type="button" data-tab="settings" aria-current={tab === "settings"} onclick={() => go("settings")}>{t("phone.tab.settings")}</button>
  </nav>
{:else if !loadError}
  <p class="screen hint" role="status">{t("ui.common.loading")}</p>
{/if}
