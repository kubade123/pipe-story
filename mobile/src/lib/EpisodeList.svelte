<script lang="ts">
  import { onMount } from "svelte";
  import type { IndexEntry } from "$shared/types";
  import { episodes, errText, getState, openUsageAccess, type PhoneState } from "./phone";
  import { t } from "$shared/i18n.svelte";
  import ReachHelp from "./ReachHelp.svelte";

  let { state: st, onopen, error = "", onstate }: { state: PhoneState; onopen: (date: string) => void; error?: string; onstate: (s: PhoneState) => void } = $props();
  let list: IndexEntry[] = $state([]);
  let loading = $state(true);
  let msg = $state("");
  let raw = $state("");

  async function load(refresh: boolean) {
    loading = true;
    try {
      const r = await episodes(refresh);
      list = r.episodes;
      msg = r.error ? errText(r.error) : "";
      raw = r.error ?? "";
      if (refresh) onstate(await getState());
    } catch (e) {
      msg = errText(e);
      raw = String(e);
    } finally {
      loading = false;
    }
  }

  onMount(async () => {
    await load(false);
    await load(true);
  });
</script>

<section class="screen" data-screen="episodes" aria-label={t("phone.tab.episodes")}>
  <div class="row" style="justify-content: space-between">
    <h1>{t("phone.tab.episodes")}</h1>
    <button type="button" class="btn" data-action="refresh" disabled={loading} onclick={() => load(true)}>{loading ? t("phone.syncing") : t("phone.refresh")}</button>
  </div>
  {#if !st.usage_access && !st.paused}
    <div class="card tint" data-testid="usage-card">
      <b>{t("phone.usage.title")}</b>
      <p class="hint">{t("phone.usage.hint")}</p>
      <button type="button" class="btn" onclick={() => openUsageAccess()}>{t("phone.usage.open")}</button>
    </div>
  {/if}
  {#if msg}<p class="hint err" role="alert">{msg}</p>{/if}
  <ReachHelp message={raw} onretry={loading ? undefined : () => load(true)} />
  {#if error}<p class="err" role="alert">{error}</p>{/if}
  {#if list.length}
    <ul class="eplist">
      {#each list as e (e.story_date)}
        <li>
          <button type="button" onclick={() => onopen(e.story_date)}>
            <span class="eyebrow">{t("ui.lookback.episode", { n: e.episode_no })} · {e.date_label}</span>
            <b>{e.title}</b>
            <small>{e.dek}</small>
            {#if e.soul_name}<small class="byline" data-testid="soul-byline">{t("ui.episode.told_by", { name: e.soul_name })}</small>{/if}
          </button>
        </li>
      {/each}
    </ul>
  {:else if !loading}
    <p class="hint">{t("phone.no_episodes")}</p>
  {/if}
</section>
