<script lang="ts">
  // 0.9 Home: the episodes as a reading feed (Latest / Starred / Saved) with a right
  // rail (today's note, proud moments, this week, on this day). The same page lists
  // the Library (starred + saved), one cast member's episodes, or search results.
    import FeedCard from "./FeedCard.svelte";
  import NewEpisode from "./NewEpisode.svelte";
  import ResumeCard from "./ResumeCard.svelte";
  import BossHome from "./BossHome.svelte";
  import TodoCard from "./TodoCard.svelte";
  import BetYesterday from "./BetYesterday.svelte";
  import Icon from "./Icon.svelte";
  import { agoToday, buildStatus, getEpisode, onAppEvent, onThisDay, runJob, searchAll, type AgoItem, type Brief, type SearchHit } from "./api";
  import Moments from "./Moments.svelte";
  import { onMount } from "svelte";
  import type { BuildFailure } from "./settings-types";
  import { eid, episodesWith, highlight, searchEpisodes, weekBars } from "./feed";
  import { fmtDate, t } from "./i18n.svelte";
  import { episodeStarred, library, saveEpisode, starEpisode, starredDates } from "./library.svelte";
  import { roleLabel, shortDate } from "./text";
  import type { IndexEntry, Moment } from "./types";

  type Kind = "home" | "library" | "cast" | "search";
  let {
    index,
    kind = "home",
    castId = "",
    query = $bindable(""),
    loading = false,
    onopen,
    onbuilt,
    onrecord,
    onlookback,
  }: {
    index: IndexEntry[];
    kind?: Kind;
    castId?: string;
    query?: string;
    loading?: boolean;
    onopen: (id: string) => void;
    /** "Build new episode" made an episode: its id */
    onbuilt?: (id: string) => void;
    onrecord?: () => void;
    onlookback?: () => void;
  } = $props();

  let tab: "latest" | "starred" | "saved" = $state("latest");
  let earlier: Brief[] = $state([]);
  let ago: AgoItem[] = $state([]);
  // 0.17 full-text hits (null = not searched yet, then the instant title/cast matches show)
  let hits: SearchHit[] | null = $state(null);
  let searching = $state(false);

  const starred = $derived(starredDates());
  const castName = $derived(index.flatMap((e) => e.cast ?? []).find((c) => c.cast_id === castId));
  const rows = $derived.by(() => {
    if (kind === "search") return searchEpisodes(index, query);
    if (kind === "cast") return episodesWith(index, castId);
    if (kind === "library") return index.filter((e) => (tab === "saved" ? library.saved.includes(e.story_date) : starred.has(e.story_date)));
    if (tab === "starred") return index.filter((e) => starred.has(e.story_date));
    if (tab === "saved") return index.filter((e) => library.saved.includes(e.story_date));
    return index;
  });
  const week = $derived(index[0] ? weekBars(index, index[0].story_date) : []);
  const maxMin = $derived(Math.max(60, ...week.map((d) => d.min ?? 0)));
  const weekMin = $derived(week.reduce((a, d) => a + (d.min ?? 0), 0));
  const proud = $derived(library.shelf.slice(0, 3));

  $effect(() => {
    if (kind === "library" && tab === "latest") tab = "starred";
  });

  // I2: the morning build failed (after its automatic tries): say so, with a "Try again" button
  let failure: BuildFailure | null = $state(null);
  let retrying = $state(false);
  let retryError = $state("");
  async function checkFailure() {
    try { failure = (await buildStatus()) ?? null; } catch { /* keep what is shown */ }
  }
  onMount(() => {
    if (kind === "home") checkFailure();
    const un = onAppEvent("morning", () => checkFailure());
    return () => { Promise.resolve(un).then((f) => f?.()); };
  });
  async function tryAgain() {
    if (!failure || retrying) return;
    const day = failure.date;
    retrying = true;
    retryError = "";
    try {
      const r = await runJob(["run", "--date", day, "--force"], () => {});
      if (r.code !== 0) retryError = (r.stderr || "").trim();
    } catch (e) {
      retryError = e instanceof Error ? e.message : String(e);
    } finally {
      retrying = false;
      await checkFailure();
      if (!failure) onbuilt?.(day);
    }
  }

  // "On this day" for the newest episode (the index may still be loading at first)
  let otdFor = "";
  $effect(() => {
    const d = index[0]?.story_date;
    if (kind !== "home" || !d || d === otdFor) return;
    otdFor = d;
    onThisDay(d).then((r) => (earlier = r.episodes)).catch(() => null);
  });

  // "Moment of the day": the newest day's moments (read from its episode file)
  let dayMoments: { date: string; lang: string; moments: Moment[] } | null = $state(null);
  let momentsFor = "";
  $effect(() => {
    const d = index[0]?.story_date;
    if (kind !== "home" || !d || d === momentsFor) return;
    momentsFor = d;
    Promise.resolve().then(() => getEpisode(d)).then((ep) => (dayMoments = { date: d, lang: ep.language ?? "en", moments: ep.moments ?? [] })).catch(() => (dayMoments = null));
  });

  // "a month / a year ago today" cards on Home, only when such an episode exists
  $effect(() => {
    if (kind !== "home") return;
    Promise.resolve().then(() => agoToday()).then((r) => (ago = r)).catch(() => (ago = []));
  });

  // search: after a short pause, over everything (the PC's pipeline answers; nothing leaves the PC)
  $effect(() => {
    const q = query.trim();
    if (kind !== "search" || q.length < 2) {
      hits = null;
      searching = false;
      return;
    }
    searching = true;
    let live = true;
    const timer = setTimeout(() => {
      Promise.resolve().then(() => searchAll(q)).then((r) => { if (live) hits = r; }).catch(() => { if (live) hits = null; }).finally(() => { if (live) searching = false; });
    }, 250);
    return () => { live = false; clearTimeout(timer); };
  });

  const hm = (m: number) => (m >= 60 ? t("ui.feed.hours", { h: Math.floor(m / 60), m: m % 60 }) : t("ui.feed.minutes", { m }));
</script>

<div class="feedwrap" data-testid="feed" data-kind={kind}>
  <div class="feed">
    {#if kind === "home"}
      <h1 class="sr-only">{t("ui.nav.home")}</h1>
    {:else if kind === "library"}
      <h1 class="page-title top">{t("ui.nav.library")}</h1>
      <p class="lede">{t("ui.feed.library_lede")}</p>
    {:else if kind === "cast"}
      <h1 class="page-title top">{castName?.name ?? castId}</h1>
      <p class="lede">{castName ? roleLabel(castName.role) + " · " : ""}{t("ui.feed.in_episodes", { count: rows.length })}</p>
    {:else}
      <h1 class="page-title top">{t("ui.nav.search")}</h1>
      <input type="search" class="bigsearch" bind:value={query} aria-label={t("ui.nav.search")} placeholder={t("ui.nav.search")} data-testid="search-page" />
      {#if hits}
        <p class="lede" data-testid="search-count">{t("ui.feed.found", { count: hits.length })}</p>
      {:else if query.trim()}
        <p class="lede">{searching ? t("ui.feed.searching") : t("ui.feed.found", { count: rows.length })}</p>
      {:else}
        <p class="lede">{t("ui.feed.search_hint")}</p>
      {/if}
    {/if}

    {#if kind === "home" && failure}
      <section class="notice err buildfail" role="alert" data-testid="build-failed">
        <p>{t("ui.home.build_failed", { date: failure.date, why: failure.why })}</p>
        {#if retryError}<p>{retryError}</p>{/if}
        <button type="button" class="btn primary" data-action="build-retry" disabled={retrying} onclick={tryAgain}>{retrying ? t("ui.health.try_again_busy") : t("ui.health.try_again")}</button>
      </section>
    {/if}
    {#if kind === "home" && dayMoments}
      {#key dayMoments.date}<Moments moments={dayMoments.moments} date={dayMoments.date} lang={dayMoments.lang} compact {onopen}
        onchange={(m) => { if (dayMoments) dayMoments = { ...dayMoments, moments: m }; }} />{/key}
    {/if}
    {#if kind === "home"}<ResumeCard />{/if}
    {#if kind === "home"}<NewEpisode onbuilt={(id) => onbuilt?.(id)} />{/if}
    {#if kind === "home" && index[0]?.boss}<BossHome boss={index[0].boss} />{/if}
    {#if kind === "home"}<TodoCard />{/if}
    {#if kind === "home" && index[0]}<BetYesterday date={index[0].story_date} />{/if}

    {#if kind === "home" || kind === "library"}
      <div class="tabs" role="tablist" aria-label={t("ui.feed.tabs")}>
        {#if kind === "home"}<button role="tab" type="button" aria-selected={tab === "latest"} data-feed-tab="latest" onclick={() => (tab = "latest")}>{t("ui.feed.latest")}</button>{/if}
        <button role="tab" type="button" aria-selected={tab === "starred"} data-feed-tab="starred" onclick={() => (tab = "starred")}>{t("ui.feed.starred")}</button>
        <button role="tab" type="button" aria-selected={tab === "saved"} data-feed-tab="saved" onclick={() => (tab = "saved")}>{t("ui.feed.saved")}</button>
      </div>
    {/if}

    {#if kind === "home" && tab === "latest" && ago.length}
      <section class="agocards" data-testid="ago-today">
        {#each ago as a (a.date)}
          <button type="button" class="ago" data-ago={a.kind} onclick={() => onopen(a.date)}>
            <span class="k">{a.kind === "month" ? t("ui.feed.ago_month") : t("ui.feed.ago_year", { count: a.n })}</span>
            <b>{a.title}</b>
            {#if a.dek}<span class="dek">{a.dek}</span>{/if}
          </button>
        {/each}
      </section>
    {/if}

    {#if kind === "search" && hits}
      <ul class="hits" data-testid="search-hits">
        {#each hits as h (h.date)}
          <li>
            <button type="button" onclick={() => onopen(h.date)}>
              <span class="k">{shortDate(h.date)}{#if h.episode_no} · {t("ui.lookback.episode", { n: h.episode_no })}{/if} · {t(`ui.feed.hit.${h.kind}`)}</span>
              <b>{h.title ?? h.date}</b>
              <span class="snip">{#each highlight(h.snippet, query) as p}{#if p.hit}<mark>{p.text}</mark>{:else}{p.text}{/if}{/each}</span>
            </button>
          </li>
        {:else}
          <li class="empty" data-testid="feed-empty">{t("ui.feed.no_results")}</li>
        {/each}
      </ul>
    {:else}
    {#each rows as e, i (eid(e))}
      <FeedCard {e} fresh={kind === "home" && tab === "latest" && i === 0} starred={episodeStarred(e.story_date) || starred.has(e.story_date)}
        saved={library.saved.includes(e.story_date)} notes={library.notes[e.story_date] ?? 0} {onopen} onstar={starEpisode} onsave={saveEpisode} />
    {:else}
      {#if loading}
        <p class="empty" role="status">{t("ui.app.loading")}</p>
      {:else}
        <p class="empty" data-testid="feed-empty">{tab === "starred" ? t("ui.lookback.proud_empty") : tab === "saved" ? t("ui.feed.saved_empty") : kind === "search" ? (query.trim() ? t("ui.feed.no_results") : "")  : t("ui.app.no_episodes")}</p>
      {/if}
    {/each}
    {/if}
  </div>

  {#if kind === "home"}
    <aside class="siderail" aria-label={t("ui.feed.rail")}>
      <section class="startnote">
        <h2>{t("ui.feed.note_title")}</h2>
        <p>{t("ui.feed.note_text")}</p>
        <button type="button" class="btn dark small" data-action="rail-note" onclick={() => onrecord?.()}><Icon name="mic" size="xs" />{t("ui.feed.note_button")}</button>
      </section>
      <section>
        <h2>{t("ui.lookback.proud")}</h2>
        {#if proud.length}
          <div class="pick">
            {#each proud as p (p.date + (p.beat_id ?? ""))}
              <button type="button" onclick={() => onopen(p.date)}><span class="k">{t("ui.lookback.episode", { n: p.episode_no })} · {shortDate(p.date)}</span><b>{p.heading ?? p.title}</b></button>
            {/each}
          </div>
        {:else}
          <p class="muted">{t("ui.lookback.proud_empty")}</p>
        {/if}
        <button type="button" class="seeall" onclick={() => onlookback?.()}>{t("ui.feed.see_lookback")}</button>
      </section>
      {#if week.length}
        <section>
          <h2>{t("ui.feed.this_week")}</h2>
          <div class="week" role="img" aria-label={t("ui.feed.week_label", { time: hm(weekMin) })}>
            {#each week as d (d.date)}<i class:q={d.quiet} class:today={d.date === index[0]?.story_date} style="height:{d.min == null ? 0 : Math.max(6, (d.min / maxMin) * 100)}%"></i>{/each}
          </div>
          <div class="weekl">{#each week as d (d.date)}<span>{fmtDate(d.date, { weekday: "narrow" })}</span>{/each}</div>
          <p class="muted">{t("ui.feed.week_total", { time: hm(weekMin), count: week.filter((d) => d.min != null).length })}</p>
        </section>
      {/if}
      {#if earlier.length}
        <section data-testid="rail-onthisday">
          <h2>{t("ui.feed.on_this_day")}</h2>
          <div class="pick">
            {#each earlier as e (e.date)}
              <button type="button" onclick={() => onopen(e.date)}><span class="k">{t("ui.episode.years_ago", { count: e.years_ago ?? 1 })}</span><b>{e.title}</b></button>
            {/each}
          </div>
        </section>
      {/if}
    </aside>
  {/if}
</div>

<style>
  .buildfail { display: grid; gap: 8px; justify-items: start; }
  .buildfail p { margin: 0; }
  .feedwrap { display: flex; justify-content: center; gap: 56px; padding: 0 24px 80px; }
  .feed { width: 100%; max-width: 680px; min-width: 0; }
  .feed .tabs { margin-top: 18px; position: sticky; top: var(--top); background: var(--paper); z-index: 5; }
  .top { margin-top: 36px; }
  .agocards { display: grid; gap: 10px; margin: 18px 0 4px; }
  .ago { display: grid; gap: 3px; text-align: left; background: var(--accent-soft); border: 0; border-radius: 10px; padding: 14px 16px; color: var(--ink); cursor: pointer; }
  .ago .k { font-size: 12px; color: var(--ink-2); }
  .ago b { font-size: 16px; line-height: 1.3; }
  .ago .dek { font-size: 13.5px; color: var(--ink-2); }
  .hits { list-style: none; margin: 0; padding: 0; display: grid; gap: 4px; }
  .hits button { display: grid; gap: 3px; width: 100%; text-align: left; background: none; border: 0; border-bottom: 1px solid var(--rule); padding: 14px 2px; color: var(--ink); cursor: pointer; }
  .hits button:hover b { text-decoration: underline; text-underline-offset: 3px; }
  .hits .k { font-size: 12px; color: var(--ink-2); }
  .hits b { font-size: 16px; line-height: 1.3; }
  .hits .snip { font-size: 14px; color: var(--ink-2); line-height: 1.5; }
  .hits mark { background: var(--accent-soft); color: var(--ink); border-radius: 3px; padding: 0 2px; }
  .bigsearch { margin: 0 0 14px; font-size: 16px !important; padding: 10px 14px !important; border-radius: 10px !important; }
  .siderail { width: 300px; flex: none; border-left: 1px solid var(--rule); padding: 32px 0 32px 32px; position: sticky; top: var(--top); align-self: flex-start; }
  .siderail h2 { font-size: 15px; margin: 0 0 12px; font-weight: 600; }
  .siderail section { margin-bottom: 32px; }
  .startnote { background: var(--accent-soft); border-radius: 10px; padding: 18px; }
  .startnote p { margin: 0 0 14px; color: var(--ink-2); font-size: 14px; }
  .pick { display: grid; gap: 14px; }
  .pick button { display: grid; gap: 3px; text-align: left; background: none; border: 0; padding: 0; color: var(--ink); cursor: pointer; }
  .pick button:hover b { text-decoration: underline; text-underline-offset: 3px; }
  .pick .k { font-size: 12px; color: var(--ink-2); }
  .pick b { font-size: 15px; line-height: 1.3; }
  .muted { color: var(--ink-2); font-size: 13.5px; margin: 10px 0 0; }
  .seeall { background: none; border: 0; padding: 0; margin-top: 12px; font-size: 13px; color: var(--ink-2); cursor: pointer; }
  .seeall:hover { color: var(--ink); }
  .week { display: flex; gap: 6px; align-items: flex-end; height: 64px; }
  .week i { display: block; flex: 1; border-radius: 3px; background: var(--a-1); opacity: .75; }
  .week i.q { background: var(--a-idle); opacity: 1; }
  .week i.today { background: var(--rail); opacity: 1; }
  .weekl { display: grid; grid-template-columns: repeat(7, 1fr); gap: 6px; font-size: 11px; color: var(--ink-3); text-align: center; margin-top: 6px; }
  @media (max-width: 1199px) { .siderail { display: none; } }
  @media (max-width: 560px) { .feedwrap { padding: 0 16px 60px; } }
</style>
