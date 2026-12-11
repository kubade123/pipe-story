<script lang="ts">
  // 0.8 phone shell (docs/mockups/app-redesign.html, approved): a top bar with the menu,
  // the wordmark, the PC's name and the Sync icon; bottom tabs for what you do every day
  // (Home, Library, Stats, Note, Settings: five, so the labels fit in 412 px); a drawer with the same places as the desktop
  // sidebar (and the recurring cast); the reader with a back arrow.
  import { onMount } from "svelte";
  import EpisodeView from "$shared/Episode.svelte";
  import DayView from "$shared/DayView.svelte";
  import type { ModeId, ModePage, PageMode } from "$shared/modes/types";
  import Icon from "$shared/Icon.svelte";
  import { castOf, dayEpisodes } from "$shared/feed";
  import DayEpisodes from "$shared/DayEpisodes.svelte";
  import type { Episode, IndexEntry } from "$shared/types";
  import EpisodeList from "./lib/EpisodeList.svelte";
  import Note from "./lib/Note.svelte";
  import Pair from "./lib/Pair.svelte";
  import PhoneSettings from "./lib/PhoneSettings.svelte";
  import SyncView from "./lib/SyncView.svelte";
  import PhoneUpdate from "./lib/PhoneUpdate.svelte";
  import PhoneStats from "./lib/PhoneStats.svelte";
  import ShareSheet from "./lib/ShareSheet.svelte";
  import PhoneTodos from "./lib/PhoneTodos.svelte";
  import { refreshPhoneUpdate } from "./lib/update-state.svelte";
  import { mmss, pollRec, rec } from "./lib/rec.svelte";
  import { ago, anyPaused, myPhotos, phoneNotes, applyLanguage, defaultNoteDay, episode as loadEpisode, episodes as loadList, syncNow, takeOpen, takeLaunch, type SharedItem, errText, getState, phoneFeedback, modes as loadModes, pauseLine, pauseRefresh, setPause, type PhoneState } from "./lib/phone";
  import { fmtWhen, t } from "$shared/i18n.svelte";
  import { roleLabel } from "$shared/text";

  type Tab = "episodes" | "library" | "stats" | "note" | "sync" | "settings";
  let st: PhoneState | null = $state(null);
  let tab: Tab = $state("episodes");
  let reading: Episode | null = $state(null);
  let readError = $state("");
  let loadError = $state("");
  let noteDay: string | null = $state(null);
  let drawer = $state(false);
  let list: IndexEntry[] = $state([]);
  let castId = $state("");
  // what the widget (record / write) and the Share menu opened the app for
  let shareItem: SharedItem | null = $state(null);
  let noteAuto: "record" | "text" | null = $state(null);
  let launchN = $state(0);

  const cast = $derived(castOf(list, 6));
  // M7: the modes the PC has built for the open day, shown read-only as tabs
  let pages: Partial<Record<PageMode, ModePage>> = $state({});
  let mode: ModeId = $state("story");
  const modeTabs = $derived<ModeId[]>(["story", ...(["data", "portfolio", "learner", "balance"] as PageMode[]).filter((m) => pages[m])]);

  async function refresh() {
    try {
      st = await getState();
      loadError = "";
    } catch (e) {
      loadError = errText(e);
    }
    // 0.16: a pause set on the PC applies as soon as the app opens
    if (st?.paired) pauseRefresh().then((s) => (st = s)).catch(() => {});
  }

  async function resumeAll() {
    try {
      st = await setPause("both", false);
    } catch (e) {
      loadError = errText(e);
    }
  }

  // 0.17 a tap on "Your story for today is ready": sync, then today's episode (else the newest)
  async function checkLaunch() {
    try {
      const r = await takeLaunch();
      if (r.share && !shareItem) shareItem = r.share;
      // "open": the recording notification was tapped (the recording goes on; nothing starts)
      if (r.note) { noteAuto = r.note === "open" ? null : r.note; launchN++; go("note"); }
    } catch {
      /* nothing was shared */
    }
  }

  async function openToday() {
    await checkLaunch();
    try {
      if (!(await takeOpen()).open) return;
      await syncNow().catch(() => null);
      const list = (await loadList(true)).episodes;
      const day = defaultNoteDay();
      const target = list.find((e) => e.story_date === day) ?? list[0];
      if (target) await open(target.story_date);
    } catch {
      /* the list on Home still works */
    }
  }

  async function open(date: string) {
    readError = "";
    drawer = false;
    try {
      reading = await loadEpisode(date);
      mode = "story";
      pages = {};
      scrollTo({ top: 0 });
      loadModes(date.slice(0, 10)).then((r) => { if (reading?.story_date === date.slice(0, 10)) pages = r.modes ?? {}; }).catch(() => (pages = {}));
    } catch (e) {
      readError = errText(e);
    }
  }

  function go(x: Tab, cast = "") {
    reading = null;
    drawer = false;
    castId = cast;
    if (x !== "note") { noteDay = null; noteAuto = null; }
    tab = x;
    scrollTo({ top: 0 });
  }

  onMount(() => {
    applyLanguage();
    refresh().then(openToday);
    void pollRec();
    refreshPhoneUpdate(true);
    // back from the Usage Access (or Install unknown apps) settings page: show the new state
    const onVis = () => { if (document.visibilityState === "visible") { refresh().then(openToday); void pollRec(); refreshPhoneUpdate(); } };
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape") drawer = false; };
    document.addEventListener("visibilitychange", onVis);
    addEventListener("keydown", onKey);
    return () => { document.removeEventListener("visibilitychange", onVis); removeEventListener("keydown", onKey); };
  });

  const TABS: { id: Tab; icon: string; key: string }[] = [
    { id: "episodes", icon: "home", key: "ui.nav.home" },
    { id: "library", icon: "library", key: "ui.nav.library" },
    { id: "stats", icon: "stats", key: "ui.nav.stats" },
    { id: "note", icon: "mic", key: "phone.tab.note" },
    { id: "sync", icon: "sync", key: "phone.tab.sync" },
    { id: "settings", icon: "settings", key: "phone.tab.settings" },
  ];
  // Sync lives in the top bar (and the drawer), not the bottom tabs
  const BOTTOM = TABS.filter((x) => x.id !== "sync");
</script>

<header class="topbar">
  {#if reading}
    <button type="button" class="iconbtn back" data-action="back" aria-label={t("phone.all_episodes")} onclick={() => (reading = null)}><Icon name="left" /></button>
    <span class="ptitle">{t("ui.lookback.episode", { n: reading.episode_no })}</span>
    <span class="grow"></span>
  {:else}
    {#if st?.paired}<button type="button" class="iconbtn" data-action="menu" aria-label={t("ui.nav.menu")} aria-expanded={drawer} onclick={() => (drawer = true)}><Icon name="menu" /></button>{/if}
    <span class="logo">Pipe<span>Story</span></span>
    <span class="grow"></span>
    {#if st?.paired}
      <div class="who">{t("phone.synced_with")}<br />{st.pc_name}</div>
      <button type="button" class="iconbtn" data-tab="sync" data-action="open-sync" aria-label={t("phone.tab.sync")} aria-current={tab === "sync"} onclick={() => go("sync")}><Icon name="sync" /></button>
    {/if}
  {/if}
</header>

{#if loadError}<p class="screen err" role="alert">{loadError}</p>{/if}
{#if st?.paired && st.last_error && st.last_sync_utc && (reading || tab !== "episodes")}<p class="screen stored" role="status" data-testid="stored-asof">{t("phone.stored_asof", { when: fmtWhen(st.last_sync_utc) })}</p>{/if}
{#if !reading}<PhoneUpdate kind="banner" />{/if}
{#if st && !reading && anyPaused(st)}
  <div class="pausebar" role="status" aria-label={t("ui.pause.banner_label")} data-testid="pause-banner">
    <Icon name="pause" size="sm" /><span>{pauseLine(st)}</span>
    <button type="button" class="btn small primary" data-action="banner-resume" onclick={resumeAll}>{t("ui.pause.resume")}</button>
  </div>
{/if}

{#if st && !st.paired}
  <Pair state={st} onpaired={(s) => { st = s; go("episodes"); }} />
{:else if st}
  {#if reading}
    {@const ep = reading}
    <div data-screen="reader">
      <main class="gutter">
        <DayEpisodes siblings={dayEpisodes(list, ep.story_date)} current={ep.episode_id ?? ep.story_date} onopen={open} />
        {#if modeTabs.length > 1}
          <DayView date={ep.story_date} bind:mode modes={modeTabs} readonly load={async (_d, m) => pages[m] ?? null}>
            {#snippet story()}<EpisodeView episode={ep} voices={false} readMine={myPhotos} notes={phoneNotes} feedback={phoneFeedback} />{/snippet}
          </DayView>
        {:else}
          <EpisodeView episode={ep} voices={false} readMine={myPhotos} notes={phoneNotes} feedback={phoneFeedback} />
        {/if}
      </main>
      <div class="screen"><button type="button" class="btn back-all" onclick={() => (reading = null)}>← {t("phone.all_episodes")}</button></div>
    </div>
    <div class="pbottom">
      <button type="button" class="btn primary" data-action="add-note" onclick={() => { const d = reading?.story_date ?? null; go("note"); noteDay = d; }}><Icon name="mic" size="xs" />{t("phone.add_note")}</button>
    </div>
  {:else if tab === "episodes" || tab === "library"}
    {#if tab === "episodes" && !castId}<PhoneTodos />{/if}
    {#key `${tab}/${castId}`}
      <EpisodeList state={st} onopen={open} error={readError} onstate={(s) => (st = s)} library={tab === "library"} {castId} onlist={(l) => (list = l)} />
    {/key}
  {:else if tab === "stats"}
    <PhoneStats onepisode={open} />
  {:else if tab === "note"}
    {#key `${noteDay}/${launchN}`}<Note state={st} forDay={noteDay} auto={noteAuto} onstate={(s) => (st = s)} />{/key}
  {:else if tab === "sync"}
    <SyncView state={st} onstate={(s) => (st = s)} />
  {:else}
    <PhoneSettings state={st} onstate={(s) => (st = s)} />
  {/if}

  {#if drawer}
    <div class="pdrawer">
      <nav class="pane" aria-label={t("ui.app.sections")}>
        <div class="dh"><span class="logo">Pipe<span>Story</span></span>
          <button type="button" class="iconbtn" aria-label={t("ui.common.close")} onclick={() => (drawer = false)}><Icon name="x" /></button></div>
        <div class="nav">
          {#each TABS as x (x.id)}
            <button type="button" aria-current={tab === x.id && !castId} onclick={() => go(x.id)}><Icon name={x.icon} />{t(x.key)}</button>
          {/each}
        </div>
        {#if cast.length}
          <hr />
          <h4>{t("ui.nav.cast")}</h4>
          <div class="castnav">
            {#each cast as c (c.cast_id)}
              <button type="button" aria-current={castId === c.cast_id} onclick={() => go("episodes", c.cast_id)}>
                <span class="tile" style="background:var(--a-{(c.name.length % 8) + 1})">{c.name.replace(/\.(exe|com)$/i, "").slice(0, 2).toUpperCase()}</span>
                <span class="nm">{c.name}</span>{#if c.fresh}<span class="new"></span>{/if}<span class="crole">{roleLabel(c.role)}</span>
              </button>
            {/each}
          </div>
        {/if}
        <div class="phone-status">
          <Icon name="phone" size="sm" />
          <div><b>{st.pc_name}</b><span class="okdot"></span>{t("phone.drawer.last_sync", { when: ago(st.last_sync_utc) })}
            <div><button type="button" class="btn small" onclick={() => go("sync")}><Icon name="sync" size="xs" />{t("phone.tab.sync")}</button></div></div>
        </div>
      </nav>
      <button type="button" class="rest" aria-label={t("ui.common.close")} onclick={() => (drawer = false)}></button>
    </div>
  {/if}

  {#if shareItem}<ShareSheet item={shareItem} onstate={(s) => (st = s)} onclose={() => (shareItem = null)} />{/if}

  {#if rec.recording && (tab !== "note" || reading)}
    <!-- B1: the recording goes on on another screen; this leads back to it -->
    <button type="button" class="recpill" class:up={reading} data-testid="rec-pill" onclick={() => go("note")}>
      <span class="recdot" aria-hidden="true"></span>{t("phone.note.rec_pill", { elapsed: mmss(rec.elapsedMs / 1000) })}
    </button>
  {/if}
  <nav class="tabbar" aria-label={t("ui.app.sections")}>
    {#each BOTTOM as x (x.id)}
      <button type="button" data-tab={x.id} class:rec={x.id === "note"} aria-current={tab === x.id && !reading}
        onclick={() => go(x.id)}><span class="ic"><Icon name={x.icon} size={x.id === "note" ? "" : "sm"} /></span>{t(x.key)}</button>
    {/each}
  </nav>
{:else if !loadError}
  <p class="screen hint" role="status">{t("ui.common.loading")}</p>
{/if}

<style>
  .pausebar { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; margin: 8px 16px 0; padding: 8px 12px; border: 1px solid var(--rule-2);
    background: var(--accent-soft); border-radius: 12px; font-size: 14px; font-weight: 600; color: var(--ink); }
  .pausebar span { flex: 1 1 180px; min-width: 0; }
  .recpill { position: fixed; left: 50%; transform: translateX(-50%); bottom: calc(68px + var(--nav-inset)); z-index: 21; display: flex; align-items: center;
    min-height: 40px; padding: 8px 16px; border-radius: 999px; border: 1px solid var(--a-3); background: var(--paper); color: var(--ink);
    font-size: 14px; font-weight: 600; box-shadow: var(--pop); white-space: nowrap; }
  .recpill.up { bottom: calc(136px + var(--nav-inset)); } /* above the reader's "Add a note" bar */
</style>
