<script lang="ts">
  // 0.15 music: "Today's soundtrack" under the story: what played, when, in which app
  // (PC or phone). Titles and artists come scrubbed from the PC; nothing is fetched.
  import Icon from "./Icon.svelte";
  import { tl } from "./i18n.svelte";
  import type { Soundtrack } from "./types";

  let { soundtrack, lang = "en" }: { soundtrack: Soundtrack; lang?: string } = $props();
  const S = $derived(tl(lang));
  // a letter tile per player, its color from the name (real icons can replace it)
  const HUES = [8, 32, 140, 200, 262, 320];
  const hue = (s: string) => HUES[[...s].reduce((a, c) => (a * 31 + c.charCodeAt(0)) >>> 0, 7) % HUES.length];
</script>

<section class="soundtrack" aria-label={S("ui.episode.soundtrack_label")} data-testid="soundtrack">
  <div class="sthead">
    <span class="eyebrow"><Icon name="music" size="xs" /> {S("story.md.soundtrack")}</span>
    <span class="listened">{S("story.md.soundtrack_listened", { time: soundtrack.listened })}</span>
  </div>
  <ol>
    {#each soundtrack.tracks as tr, i (i)}
      <li data-testid="track">
        <span class="time">{tr.start}</span>
        <span class="tile" style="--h:{hue(tr.app)}" aria-hidden="true">{tr.app.slice(0, 1)}</span>
        <span class="what"><b>{tr.title}</b>{#if tr.artist}<span class="by">{tr.artist}</span>{/if}</span>
        <span class="app">{tr.app}{#if tr.device === "phone"}<span class="dev">{S("ui.episode.on_phone_short")}</span>{/if}</span>
      </li>
    {/each}
  </ol>
  {#if soundtrack.top_artists.length > 1}
    <p class="top">{S("ui.episode.top_artists", { list: soundtrack.top_artists.join(", ") })}</p>
  {/if}
</section>

<style>
  .soundtrack { margin: 8px 0 36px; padding: 18px 0 6px; border-top: 1px solid var(--rule); }
  .sthead { display: flex; justify-content: space-between; align-items: baseline; gap: 12px; flex-wrap: wrap; margin-bottom: 8px; }
  .eyebrow { display: inline-flex; gap: 6px; align-items: center; font-size: 12px; text-transform: uppercase; letter-spacing: .08em; color: var(--ink-3); font-weight: 600; }
  .listened { font-size: 13px; color: var(--ink-2); font-variant-numeric: tabular-nums; }
  ol { list-style: none; margin: 0; padding: 0; }
  li { display: grid; grid-template-columns: 3.2em 26px minmax(0, 1fr) auto; gap: 10px; align-items: center; padding: 8px 0; border-bottom: 1px solid var(--rule); }
  li:last-child { border-bottom: 0; }
  .time { font-size: 13px; color: var(--ink-3); font-variant-numeric: tabular-nums; }
  .tile { width: 26px; height: 26px; border-radius: 7px; display: grid; place-items: center; font: 700 13px/1 var(--sans); color: #fff; background: hsl(var(--h) 45% 42%); }
  .what { min-width: 0; display: flex; flex-direction: column; }
  .what b { font-weight: 600; font-size: 15px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .by { font-size: 13.5px; color: var(--ink-2); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .app { font-size: 12.5px; color: var(--ink-3); white-space: nowrap; display: inline-flex; gap: 6px; align-items: center; }
  .dev { font-size: 11px; border: 1px solid var(--rule-2); border-radius: 999px; padding: 0 7px; }
  .top { margin: 10px 0 0; font-size: 13.5px; color: var(--ink-2); }
  @media (max-width: 560px) {
    li { grid-template-columns: 3em 24px minmax(0, 1fr); }
    .app { grid-column: 3; }
  }
</style>
