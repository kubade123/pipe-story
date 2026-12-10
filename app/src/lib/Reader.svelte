<script lang="ts">
  // 0.9 reader: the episode (or M7's day tabs around it) in a centered column, with a
  // narrow "season" column on wide windows: the season and week, this week's
  // episodes, and the cast of this day.
  import type { Snippet } from "svelte";
  import { eid, isoWeek, sameWeek } from "./feed";
  import { t } from "./i18n.svelte";
  import { castIcon } from "./icons.svelte";
  import { roleLabel, shortDate } from "./text";
  import type { Episode, IndexEntry } from "./types";

  let { episode, index, onopen, oncast, children }: {
    episode: Episode;
    index: IndexEntry[];
    onopen: (date: string) => void;
    oncast?: (castId: string) => void;
    children: Snippet;
  } = $props();

  const wk = $derived(isoWeek(episode.story_date));
  const week = $derived(sameWeek(index, episode.story_date));
  const season = $derived(index.filter((e) => e.story_date.startsWith(episode.story_date.slice(0, 4))).length);
  const cast = $derived(episode.cast.filter((c) => c.role !== "hero"));
</script>

<div class="reader" data-testid="reader">
  <aside class="pub" aria-label={t("ui.reader.season_label")}>
    <div class="art" aria-hidden="true">{episode.story_date.slice(0, 4)}</div>
    <div class="ptitle">{t("ui.lookback.season", { year: episode.story_date.slice(0, 4) })}</div>
    <div>{t("ui.reader.week", { week: wk[1] })} · {t("ui.lookback.episodes", { count: season })}</div>
    {#if week.length > 1}
      <ol>
        {#each week as e (eid(e))}
          <li><button type="button" aria-current={eid(e) === (episode.episode_id ?? episode.story_date)} onclick={() => onopen(eid(e))}>{shortDate(e.story_date)}{e.window ? ` ${e.window}` : ""} · {e.title}</button></li>
        {/each}
      </ol>
    {/if}
    {#if cast.length}
      <div class="ch">{t("ui.reader.in_this_episode")}</div>
      <ul>
        {#each cast as c (c.cast_id)}
          {@const det = episode.cast_details?.[c.cast_id]}
          {@const ic = castIcon(c.cast_id)}
          <li><button type="button" onclick={() => oncast?.(c.cast_id)}><b>{#if ic}<img class="ico inl" src={ic} alt="" data-icon />{/if}{c.name}</b><span>{roleLabel(c.role)}{det?.appearances ? ` · ${t("ui.reader.appearances", { count: det.appearances })}` : ""}</span></button></li>
        {/each}
      </ul>
    {/if}
  </aside>
  <div class="story-col">
    <div class="publine">{t("ui.lookback.season", { year: episode.story_date.slice(0, 4) })} · {t("ui.reader.week", { week: wk[1] })}</div>
    {@render children()}
  </div>
</div>

<style>
  .reader { display: flex; justify-content: center; gap: 48px; padding: 0 24px; }
  .pub { width: 200px; flex: none; padding-top: 34px; position: sticky; top: var(--top); align-self: flex-start; font-size: 13px; color: var(--ink-2); max-height: calc(100vh - var(--top)); overflow: auto; }
  .art { width: 48px; height: 48px; border-radius: 8px; background: linear-gradient(140deg, #e2b04a, #c2543f 55%, #5a2f6b); display: grid; place-items: center; color: #fff; font: 700 14px var(--serif); }
  .ptitle { font-family: var(--serif); font-size: 20px; font-weight: 700; color: var(--ink); line-height: 1.2; margin: 10px 0 4px; }
  ol { list-style: none; padding: 0; margin: 14px 0 22px; border-left: 1px solid var(--rule-2); }
  ol button { display: block; width: 100%; text-align: left; background: none; border: 0; border-left: 2px solid transparent; margin-left: -1px; padding: 5px 0 5px 12px; color: var(--ink-2); font-size: 13px; cursor: pointer; }
  ol button:hover { color: var(--ink); }
  ol button[aria-current="true"] { color: var(--ink); border-left-color: var(--rail); }
  .ch { font-weight: 600; color: var(--ink); margin: 8px 0; }
  ul { list-style: none; padding: 0; margin: 0; display: grid; gap: 2px; }
  ul button { display: grid; width: 100%; text-align: left; background: none; border: 0; padding: 6px 8px; margin-left: -8px; border-radius: 8px; color: var(--ink); cursor: pointer; font-size: 13.5px; }
  ul button:hover { background: var(--bg-3); }
  ul span { font-size: 12px; color: var(--ink-3); }
  .story-col { width: 100%; max-width: 680px; min-width: 0; }
  .story-col :global(.col) { max-width: none; }
  .publine { display: none; font-size: 13px; color: var(--ink-2); margin-top: 20px; }
  @media (max-width: 1199px) { .pub { display: none; } .publine { display: block; } }
  /* the episode's side panel (lenses, question, soundtrack, pictures) sits right of the story from
     1200 px; the season column needs 1400 px next to it */
  @media (min-width: 1200px) { .story-col:has(:global(.ep-side)) { max-width: 1000px; } .reader:has(:global(.ep-side)) { gap: 32px; } .reader:has(:global(.ep-side)) .pub { width: 184px; } }
  @media (max-width: 1399px) { .reader:has(:global(.ep-side)) .pub { display: none; } .reader:has(:global(.ep-side)) .publine { display: block; } }
  @media (max-width: 560px) { .reader { padding: 0 16px; } }
</style>
