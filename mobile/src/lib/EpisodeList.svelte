<script lang="ts">
  import { onMount } from "svelte";
  import type { IndexEntry } from "$shared/types";
  import { episodes, getState, openUsageAccess, type PhoneState } from "./phone";
  import ReachHelp from "./ReachHelp.svelte";

  let { state: st, onopen, error = "", onstate }: { state: PhoneState; onopen: (date: string) => void; error?: string; onstate: (s: PhoneState) => void } = $props();
  let list: IndexEntry[] = $state([]);
  let loading = $state(true);
  let msg = $state("");

  async function load(refresh: boolean) {
    loading = true;
    try {
      const r = await episodes(refresh);
      list = r.episodes;
      msg = r.error ?? "";
      if (refresh) onstate(await getState());
    } catch (e) {
      msg = String(e);
    } finally {
      loading = false;
    }
  }

  onMount(async () => {
    await load(false);
    await load(true);
  });
</script>

<section class="screen" data-screen="episodes" aria-label="Episodes">
  <div class="row" style="justify-content: space-between">
    <h1>Episodes</h1>
    <button type="button" class="btn" disabled={loading} onclick={() => load(true)}>{loading ? "Syncing…" : "Refresh"}</button>
  </div>
  {#if !st.usage_access && !st.paused}
    <div class="card tint" data-testid="usage-card">
      <b>Add your phone time to the story?</b>
      <p class="hint">Turn on Usage Access for PipeStory. It sees app names and how long they were open, never what is inside them.</p>
      <button type="button" class="btn" onclick={() => openUsageAccess()}>Open Usage Access</button>
    </div>
  {/if}
  {#if msg}<p class="hint err" role="alert">{msg}</p>{/if}
  <ReachHelp message={msg} onretry={loading ? undefined : () => load(true)} />
  {#if error}<p class="err" role="alert">{error}</p>{/if}
  {#if list.length}
    <ul class="eplist">
      {#each list as e (e.story_date)}
        <li>
          <button type="button" onclick={() => onopen(e.story_date)}>
            <span class="eyebrow">Episode {e.episode_no} · {e.date_label}</span>
            <b>{e.title}</b>
            <small>{e.dek}</small>
          </button>
        </li>
      {/each}
    </ul>
  {:else if !loading}
    <p class="hint">No episodes yet. Your PC writes one every morning; they appear here after a sync.</p>
  {/if}
</section>
