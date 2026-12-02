<script lang="ts">
  // 0.17: a day can have several episodes (a morning one built on demand, the afternoon,
  // the rest of the day in the morning build). This lists them in order above the reader;
  // it shows nothing for a day with one episode.
  import { eid } from "./feed";
  import { t } from "./i18n.svelte";
  import type { IndexEntry } from "./types";

  let { siblings, current, onopen }: { siblings: IndexEntry[]; current: string; onopen: (id: string) => void } = $props();
</script>

{#if siblings.length > 1}
  <nav class="dayeps" aria-label={t("ui.episode.day_episodes")} data-testid="day-episodes">
    {#each siblings as e (eid(e))}
      <button type="button" aria-current={eid(e) === current} data-episode-id={eid(e)} onclick={() => onopen(eid(e))}>
        {t("ui.episode.day_part", { n: e.episode_no, window: e.window ?? "" }).replace(/ · $/, "")}
      </button>
    {/each}
  </nav>
{/if}

<style>
  .dayeps { display: flex; flex-wrap: wrap; gap: 8px; margin: 18px 0 0; }
  button { background: none; border: 1px solid var(--rule-2); border-radius: 999px; padding: 5px 12px; font-size: 13px; color: var(--ink-2); cursor: pointer; }
  button:hover { color: var(--ink); }
  button[aria-current="true"] { color: var(--ink); border-color: var(--rail); background: var(--bg-3); font-weight: 600; }
</style>
