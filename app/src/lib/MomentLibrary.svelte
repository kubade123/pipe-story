<script lang="ts">
  // Moments page (PRD M3): every moment, newest first, as a grid. Filters (kind, month, text, starred
  // only; discarded hidden unless asked), an "on this day" strip, and a detail view with all media,
  // the voice line, star/discard, a link to the episode and the meme card. The list is cut into pages
  // ("Show more") and a thumbnail is only fetched for the cards on screen.
  import { onMount } from "svelte";
  import Meme from "./Meme.svelte";
  import Reel from "./Reel.svelte";
  import PhotoFace from "./PhotoFace.svelte";
  import { t, tm, type Msg, msg } from "./i18n.svelte";
  import { KINDS, PAGE, coverOf, filterMoments, monthsOf, onThisDay, type Filters } from "./momentLibrary";
  import { photoSrc } from "./photos";
  import { shortDate } from "./text";
  import type { Moment, MomentKind, Photo } from "./types";

  let { onopen, today = "", load }: {
    onopen?: (date: string) => void;
    /** "YYYY-MM-DD" (tests, previews); default: the local date */
    today?: string;
    /** where the list comes from (tests); default: the pipeline */
    load?: () => Promise<Moment[]>;
  } = $props();

  let all: Moment[] = $state([]);
  let loaded = $state(false);
  let error: Msg | string = $state("");
  let kind: MomentKind | "" = $state("");
  let month = $state("");
  let q = $state("");
  let starredOnly = $state(false);
  let showDiscarded = $state(false);
  let limit = $state(PAGE);
  let openId = $state("");
  let memeFor = $state("");
  let srcs: Record<string, string> = $state({});
  let busy = $state("");

  const now = $derived(today || new Date().toLocaleDateString("sv"));
  const filters = $derived<Filters>({ kind, month, q, starredOnly, showDiscarded });
  const shown = $derived(filterMoments(all, filters));
  const page = $derived(shown.slice(0, limit));
  const months = $derived(monthsOf(all));
  const ago = $derived(onThisDay(all, now));
  const opened = $derived(all.find((m) => m.moment_id === openId) ?? null);
  const pkey = (p: Photo) => `${p.kind}:${p.photo_id ?? p.shot_id ?? p.beat_id}`;
  const photosOf = (m: Moment) => m.media.flatMap((x) => (x.type === "photo" ? [x.photo] : []));

  onMount(async () => {
    try {
      all = await (load ? load() : import("./api").then((a) => a.momentsList()));
    } catch (e) {
      error = (e as Error).message || msg("ui.errors.stopped", { code: 1 });
    }
    loaded = true;
  });
  // a filter change starts at the first page again
  $effect(() => { void [kind, month, q, starredOnly, showDiscarded]; limit = PAGE; });
  // thumbnails only for what is on screen (the cache in photos.ts holds the rest)
  $effect(() => {
    for (const m of [...page, ...ago.map((a) => a.moment)]) {
      const p = coverOf(m);
      if (!p || srcs[pkey(p)] !== undefined) continue;
      srcs[pkey(p)] = "";
      photoSrc(m.story_date, p, "thumb")?.then((u) => (srcs[pkey(p)] = u)).catch(() => null);
    }
  });
  $effect(() => {
    if (!opened) return;
    for (const p of photosOf(opened)) {
      const k = "full:" + pkey(p);
      if (srcs[k] !== undefined) continue;
      srcs[k] = "";
      photoSrc(opened.story_date, p, "full")?.then((u) => (srcs[k] = u)).catch(() => null);
    }
  });

  async function set(m: Moment, state: Moment["state"]) {
    busy = m.moment_id;
    error = "";
    try {
      const { momentSet } = await import("./api");
      const r = await momentSet(m.moment_id, state);
      if (!r.ok) throw new Error(r.message ?? "");
      all = all.map((x) => (x.moment_id === m.moment_id ? { ...x, state } : x));
    } catch (e) {
      error = (e as Error).message || msg("ui.errors.stopped", { code: 1 });
    } finally {
      busy = "";
    }
  }
  const kindName = (k: string) => t(`story.moments.kind.${k}`);
  const monthName = (ym: string) => new Date(`${ym}-15T12:00:00`).toLocaleDateString(undefined, { month: "long", year: "numeric" });
  const span = (m: Moment) => (m.start === m.end ? m.start : `${m.start}–${m.end}`);
</script>

{#snippet card(m: Moment, extra: string = "")}
  {@const p = coverOf(m)}
  <button type="button" class="card k-{m.kind}" class:off={m.state === "discarded"} data-testid="lib-moment" data-kind={m.kind} data-state={m.state} data-id={m.moment_id}
    onclick={() => { openId = m.moment_id; memeFor = ""; }}>
    <span class="cover">{#if p}<PhotoFace photo={p} src={srcs[pkey(p)] || null} />{:else}<span class="nocover" aria-hidden="true">{kindName(m.kind)[0]}</span>{/if}
      {#if m.state === "starred"}<span class="star" aria-label={t("ui.moments.unstar")}>★</span>{/if}</span>
    <span class="meta"><span class="chip">{kindName(m.kind)}</span>{#if m.state === "discarded"}<span class="tag">{t("ui.moments.lib.discarded_tag")}</span>{/if}</span>
    <span class="ttl">{m.title}</span>
    <span class="on">{extra || shortDate(m.story_date)}</span>
  </button>
{/snippet}

<section class="col page gutter lib" data-testid="moment-library" aria-label={t("ui.moments.lib.title")}>
  {#if opened}
    {@const m = opened}
    {@const voice = m.media.find((x) => x.type === "voice")}
    {@const song = m.media.find((x) => x.type === "song")}
    <div class="detail" data-testid="moment-detail" data-id={m.moment_id}>
      <button type="button" class="linkish" data-action="moment-close" onclick={() => (openId = "")}><span aria-hidden="true">←</span> {t("ui.common.back")}</button>
      <div class="meta"><span class="chip k-{m.kind}">{kindName(m.kind)}</span><span class="on">{shortDate(m.story_date)} · {span(m)}</span></div>
      <h1 class="page-title">{m.title}</h1>
      <p class="cap">{m.caption}</p>
      {#if voice && voice.type === "voice" && voice.quote}<p class="extra"><b>{t("ui.moments.voice")}</b> “{voice.quote}”</p>{/if}
      {#if song && song.type === "song"}<p class="extra"><b>{t("ui.moments.song")}</b> {song.title}{song.artist ? ` · ${song.artist}` : ""}</p>{/if}
      <div class="media">
        {#each photosOf(m) as p (pkey(p))}<div class="big"><PhotoFace photo={p} src={srcs["full:" + pkey(p)] || null} /></div>{/each}
      </div>
      <div class="actions">
        <button type="button" class="act" aria-pressed={m.state === "starred"} data-action="moment-star" disabled={busy === m.moment_id}
          onclick={() => set(m, m.state === "starred" ? "auto" : "starred")}>{m.state === "starred" ? "★" : "☆"} {m.state === "starred" ? t("ui.moments.unstar") : t("ui.moments.star")}</button>
        {#if m.state === "discarded"}
          <button type="button" class="act" data-action="moment-restore" disabled={busy === m.moment_id} onclick={() => set(m, "auto")}>{t("ui.moments.lib.restore")}</button>
        {:else}
          <button type="button" class="act" data-action="moment-discard" disabled={busy === m.moment_id} onclick={() => { set(m, "discarded"); openId = ""; }}>{t("ui.moments.discard")}</button>
        {/if}
        <button type="button" class="act" data-action="moment-episode" onclick={() => onopen?.(m.story_date)}>{t("ui.moments.lib.episode")}</button>
        <button type="button" class="act" class:hot={m.kind === "funny"} data-action="moment-meme" aria-expanded={memeFor === m.moment_id} onclick={() => (memeFor = memeFor === m.moment_id ? "" : m.moment_id)}>{t("ui.moments.meme.make")}</button>
      </div>
      {#if memeFor === m.moment_id}{#key m.moment_id}<Meme moment={m} />{/key}{/if}
      {#key m.story_date}<Reel date={m.story_date} />{/key}
      {#if error}<p class="status err" role="alert">{tm(error)}</p>{/if}
    </div>
  {:else}
    <h1 class="page-title">{t("ui.moments.lib.title")}</h1>
    <p class="lede">{t("ui.moments.lib.lede")}</p>

    {#if ago.length}
      <div class="strip" data-testid="on-this-day">
        <h2 class="eyebrow">{t("ui.moments.lib.on_this_day")}</h2>
        <div class="row">
          {#each ago.slice(0, 6) as a (a.moment.moment_id)}{@render card(a.moment, t("ui.moments.lib.years_ago", { count: a.yearsAgo }))}{/each}
        </div>
      </div>
    {/if}

    <div class="filters" role="search">
      <input type="search" bind:value={q} placeholder={t("ui.moments.lib.search")} aria-label={t("ui.moments.lib.search")} data-testid="lib-search" />
      <select bind:value={kind} aria-label={t("ui.moments.lib.all_kinds")} data-testid="lib-kind">
        <option value="">{t("ui.moments.lib.all_kinds")}</option>
        {#each KINDS as k (k)}<option value={k}>{kindName(k)}</option>{/each}
      </select>
      <select bind:value={month} aria-label={t("ui.moments.lib.all_months")} data-testid="lib-month">
        <option value="">{t("ui.moments.lib.all_months")}</option>
        {#each months as ym (ym)}<option value={ym}>{monthName(ym)}</option>{/each}
      </select>
      <label class="chk"><input type="checkbox" bind:checked={starredOnly} data-testid="lib-starred" /> {t("ui.moments.lib.starred_only")}</label>
      <label class="chk"><input type="checkbox" bind:checked={showDiscarded} data-testid="lib-discarded" /> {t("ui.moments.lib.show_discarded")}</label>
    </div>

    {#if loaded && !all.length && !error}
      <p class="status" data-testid="lib-empty">{t("ui.moments.lib.empty")}</p>
    {:else if loaded && !shown.length}
      <p class="status" data-testid="lib-none">{t("ui.moments.lib.none")}</p>
    {:else}
      <p class="count" data-testid="lib-count">{t("ui.moments.lib.count", { count: shown.length })}</p>
      <div class="grid">{#each page as m (m.moment_id)}{@render card(m)}{/each}</div>
      {#if shown.length > page.length}
        <p><button type="button" class="act" data-action="lib-more" onclick={() => (limit += PAGE)}>{t("ui.moments.lib.more")}</button></p>
      {/if}
    {/if}
    {#if error}<p class="status err" role="alert">{tm(error)}</p>{/if}
  {/if}
</section>

<style>
  .lib { padding-bottom: 40px; }
  .eyebrow { margin: 0 0 8px; font: 600 12px/1.2 var(--sans); letter-spacing: .06em; text-transform: uppercase; color: var(--ink-2); }
  .strip { margin: 14px 0 6px; }
  .row { display: flex; gap: 12px; overflow-x: auto; padding-bottom: 6px; }
  .row .card { flex: 0 0 170px; }
  .filters { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; margin: 14px 0 8px; }
  .filters input[type="search"], .filters select { width: auto; font: inherit; font-size: 13.5px; padding: 6px 9px; border: 1px solid var(--rule-2); border-radius: 8px; background: var(--paper); color: var(--ink); }
  .filters input[type="search"] { flex: 1 1 200px; min-width: 0; }
  .chk input { width: auto; }
  .chk { display: inline-flex; gap: 6px; align-items: center; font-size: 13px; color: var(--ink-2); }
  .count { margin: 4px 0 10px; font-size: 12.5px; color: var(--ink-2); }
  .grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(170px, 1fr)); gap: 14px; }
  .card { display: flex; flex-direction: column; gap: 4px; text-align: left; font: inherit; color: var(--ink); background: var(--paper); border: 1px solid var(--rule); border-radius: 12px; padding: 0 0 10px; overflow: hidden; cursor: pointer; content-visibility: auto; contain-intrinsic-size: 230px; }
  .card:hover { border-color: var(--rule-2); }
  .card.off { opacity: .6; }
  .cover { position: relative; display: grid; place-items: center; aspect-ratio: 4 / 3; background: var(--bg-3); overflow: hidden; container-type: inline-size; }
  .cover :global(.photo) { width: 75%; height: 100%; aspect-ratio: auto; }
  .nocover { font: 700 40px/1 var(--serif, var(--sans)); color: var(--ink-3); }
  .star { position: absolute; top: 6px; right: 8px; color: #e7a900; font-size: 16px; text-shadow: 0 1px 2px rgba(0, 0, 0, .4); }
  .meta { display: flex; gap: 6px; align-items: center; padding: 6px 10px 0; }
  .chip { font: 600 11px/1 var(--sans); padding: 4px 8px; border-radius: 999px; background: var(--accent-soft); color: var(--ink); }
  .k-funny .chip, .chip.k-funny { background: #fde9c8; color: #5a3b00; }
  .k-best .chip, .chip.k-best { background: #d8f1e5; color: #0f4d34; }
  .k-late_night .chip, .chip.k-late_night { background: #dfe0f6; color: #24275e; }
  .k-starred .chip, .chip.k-starred { background: #fbe3a1; color: #4d3800; }
  .tag { font-size: 11px; color: var(--ink-3); }
  .ttl { padding: 0 10px; font: 700 14.5px/1.25 var(--serif, var(--sans)); }
  .on { padding: 0 10px; font-size: 12px; color: var(--ink-2); }
  .detail .meta { padding: 10px 0 0; }
  .detail .on { padding: 0; }
  .cap { font-size: 15.5px; line-height: 1.5; margin: 6px 0; }
  .extra { margin: 2px 0; font-size: 13.5px; color: var(--ink-2); }
  .media { display: grid; grid-template-columns: repeat(auto-fill, minmax(240px, 1fr)); gap: 12px; margin: 14px 0; }
  .big { aspect-ratio: 4 / 3; background: var(--bg-3); border-radius: 10px; overflow: hidden; display: grid; place-items: center; container-type: inline-size; }
  .big :global(.photo) { width: 100%; height: 100%; aspect-ratio: auto; }
  .actions { display: flex; flex-wrap: wrap; gap: 8px; margin: 8px 0; }
  .act { background: none; border: 1px solid var(--rule-2); border-radius: 999px; padding: 6px 14px; font: inherit; font-size: 13px; color: var(--ink); cursor: pointer; }
  .act.hot { border-color: #e7c35a; }
  .act[aria-pressed="true"] { color: #b07800; border-color: #e7c35a; }
  .act:disabled { opacity: .6; cursor: default; }
  .status { font-size: 13px; color: var(--ink-2); }
  .status.err { color: var(--a-3); }
  .linkish { background: none; border: 0; padding: 0; color: var(--rail); cursor: pointer; font: inherit; }
  @media (prefers-color-scheme: dark) {
    :global(:root:not([data-theme="light"])) .chip.k-funny, :global(:root:not([data-theme="light"])) .k-funny .chip { background: #4a3810; color: #fde9c8; }
    :global(:root:not([data-theme="light"])) .chip.k-best, :global(:root:not([data-theme="light"])) .k-best .chip { background: #133f2c; color: #d8f1e5; }
    :global(:root:not([data-theme="light"])) .chip.k-late_night, :global(:root:not([data-theme="light"])) .k-late_night .chip { background: #282b5c; color: #dfe0f6; }
    :global(:root:not([data-theme="light"])) .chip.k-starred, :global(:root:not([data-theme="light"])) .k-starred .chip { background: #4d3a06; color: #fbe3a1; }
  }
  :global(:root[data-theme="dark"]) .chip.k-funny, :global(:root[data-theme="dark"]) .k-funny .chip { background: #4a3810; color: #fde9c8; }
  :global(:root[data-theme="dark"]) .chip.k-best, :global(:root[data-theme="dark"]) .k-best .chip { background: #133f2c; color: #d8f1e5; }
  :global(:root[data-theme="dark"]) .chip.k-late_night, :global(:root[data-theme="dark"]) .k-late_night .chip { background: #282b5c; color: #dfe0f6; }
  :global(:root[data-theme="dark"]) .chip.k-starred, :global(:root[data-theme="dark"]) .k-starred .chip { background: #4d3a06; color: #fbe3a1; }
</style>
