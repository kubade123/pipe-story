<script lang="ts">
  // One episode as a feed row (0.9): storyteller · Episode N · date, headline, dek,
  // thumbnail, then proud star, screen time, notes, and save.
  import Icon from "./Icon.svelte";
  import Thumb from "./Thumb.svelte";
  import { eid, storytellerMark } from "./feed";
  import { fmtMinutes, t } from "./i18n.svelte";
  import { shortDate } from "./text";
  import type { IndexEntry } from "./types";

  let {
    e,
    starred = false,
    saved = false,
    notes = 0,
    fresh = false,
    shots = true,
    onopen,
    onstar,
    onsave,
  }: {
    e: IndexEntry;
    starred?: boolean;
    saved?: boolean;
    notes?: number;
    fresh?: boolean;
    shots?: boolean;
    onopen: (date: string) => void;
    onstar?: (date: string, on: boolean) => void;
    onsave?: (date: string, on: boolean) => void;
  } = $props();

  const who = $derived(e.soul_name ?? (["roast", "coach", "noir"].includes(e.voice) ? t(`ui.voices.${e.voice}`) : e.voice));
  const mark = $derived(storytellerMark(e.voice, e.soul_name));
</script>

<article class="feedrow" class:quiet={e.quiet_day} data-testid="feed-card" data-date={e.story_date} lang={e.language ?? "en"}>
  <div class="kicker-row">
    <span class="avatar sm {mark.cls}" aria-hidden="true">{mark.letters}</span>
    <span class="ellip"><b>{who}</b> · {t("ui.lookback.episode", { n: e.episode_no })} · {shortDate(e.story_date)}{#if e.window} · {e.window}{/if}</span>
    {#if fresh}<span class="badge">{t("ui.feed.new")}</span>{/if}
  </div>
  <button type="button" class="cbody" onclick={() => onopen(eid(e))}>
    <span class="txt"><span class="h">{e.title}</span><span class="d">{e.dek}</span></span>
    <Thumb photo={e.photo} date={e.story_date} {shots} poster={e.poster} title={e.title} no={e.episode_no} lang={e.language} />
  </button>
  <div class="meta">
    {#if onstar}
      <button type="button" class="m mstar" aria-pressed={starred} data-testid="feed-star" onclick={() => onstar?.(e.story_date, !starred)}
        aria-label={starred ? t("ui.episode.unstar") : t("ui.episode.star_label")}><Icon name="star" size="xs" /></button>
    {:else if starred}
      <span class="m mstar" aria-label={t("ui.episode.proud")} role="img"><Icon name="star" size="xs" /></span>
    {/if}
    {#if e.screen}<span class="m" title={t("ui.feed.on_screen")}><Icon name="clock" size="xs" />{e.screen_min != null ? fmtMinutes(e.screen_min) : e.screen}</span>{/if}
    {#if notes}<span class="m" title={t("ui.feed.notes", { count: notes })}><Icon name="comment" size="xs" />{notes}</span>{/if}
    <span class="chips">
      {#if e.quiet_day}<span class="chip quiet">{t("ui.episode.quiet_day")}</span>{/if}
      {#if e.validation_status === "template"}<span class="chip quiet">{t("ui.feed.template")}</span>{/if}
    </span>
    {#if onsave}
      <span class="end">
        <button type="button" class="iconbtn bm" aria-pressed={saved} data-testid="feed-save" onclick={() => onsave?.(e.story_date, !saved)}
          aria-label={saved ? t("ui.feed.unsave") : t("ui.feed.save")}><Icon name="bookmark" size="sm" /></button>
      </span>
    {/if}
  </div>
</article>

<style>
  .feedrow { padding: 24px 0 14px; border-bottom: 1px solid var(--rule); }
  .kicker-row { display: flex; align-items: center; gap: 8px; font-size: 13px; color: var(--ink-2); min-width: 0; }
  .kicker-row b { color: var(--ink); font-weight: 500; }
  .ellip { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; min-width: 0; }
  .avatar.sm { width: 22px; height: 22px; font-size: 9px; }
  .cbody { display: flex; gap: 28px; justify-content: space-between; margin-top: 10px; text-align: left; background: none; border: 0; padding: 0; width: 100%; color: inherit; cursor: pointer; }
  .txt { min-width: 0; display: grid; gap: 6px; align-content: start; }
  .h { font-size: 22px; line-height: 1.25; letter-spacing: -.015em; font-weight: 700; text-wrap: pretty; overflow-wrap: anywhere; }
  .quiet .h { color: var(--ink-2); font-weight: 600; }
  .d { color: var(--ink-2); font-size: 15.5px; line-height: 1.5; display: -webkit-box; -webkit-line-clamp: 2; line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; }
  .cbody:hover .h { text-decoration: underline; text-decoration-thickness: 1px; text-underline-offset: 3px; }
  .meta { display: flex; align-items: center; gap: 16px; margin-top: 12px; font-size: 13px; color: var(--ink-2); flex-wrap: wrap; }
  .m { display: inline-flex; align-items: center; gap: 5px; white-space: nowrap; background: none; border: 0; color: inherit; padding: 2px; font: inherit; }
  /* 32px hit area, the icon keeps its size */
  button.mstar { min-width: 32px; min-height: 32px; justify-content: center; margin: -6px; }
  .mstar[aria-pressed="true"], span.mstar { color: var(--a-2); }
  .mstar[aria-pressed="true"] :global(svg), span.mstar :global(svg) { fill: currentColor; }
  .chips { display: inline-flex; gap: 6px; flex-wrap: wrap; }
  .end { margin-left: auto; }
  .end .iconbtn { width: 34px; height: 34px; }
  .bm[aria-pressed="true"] { color: var(--ink); }
  .bm[aria-pressed="true"] :global(svg) { fill: currentColor; }
  @media (max-width: 560px) {
    .feedrow { padding: 18px 0 10px; }
    .cbody { gap: 14px; }
    .h { font-size: 18px; }
    .d { font-size: 14.5px; }
    .meta { gap: 12px; }
  }
</style>
