<script lang="ts">
  // 0.13 Stats on the phone: the desktop's Stats page (the same component) over the pages the
  // PC computed and sent (docs/ANDROID_COMPANION.md §3.7). Opens at once from what the phone
  // already has and says "as of" when the PC made it; the PC is asked in the background (and
  // when you tap Refresh). PC off or not on this network: the last numbers stay.
  import { onMount } from "svelte";
  import StatsPage from "$shared/stats/StatsPage.svelte";
  import type { StatsPage as Page } from "$shared/stats/types";
  import { setIconSource } from "$shared/icons.svelte";
  import { fmtWhen, t } from "$shared/i18n.svelte";
  import { errText, inApp, statsIcons, statsIndex, toast, type StatsIndex } from "./phone";
  import PullRefresh from "./PullRefresh.svelte";
  import { cacheSource } from "./stats";

  let { onepisode }: { onepisode?: (date: string) => void } = $props();

  let index: StatsIndex | null = $state(null);
  let version = $state(0); // a newer index from the PC draws the page again
  let refreshing = $state(false);
  let problem = $state("");
  let first: Promise<void> | null = null;
  let asked = false; // the PC has been asked since this screen opened

  /** The cached index; with `retry`, a missing one is asked from the PC (it may need a minute the first time). */
  async function getIndex(retry: boolean): Promise<StatsIndex | null> {
    if (index) return index;
    await (first ??= load(false));
    if (!index && retry) await load(true);
    return index;
  }

  async function load(refresh: boolean) {
    if (refresh) asked = true;
    try {
      const r = await statsIndex(refresh);
      if (r.error) problem = errText(r.error); else problem = "";
      index = r.index;
    } catch (e) {
      problem = errText(e);
    }
  }

  async function refresh() {
    refreshing = true;
    asked = true;
    const before = index?.generated_utc;
    try {
      const r = await statsIndex(true);
      problem = r.error ? errText(r.error) : "";
      if (r.index) {
        const changed = r.index.generated_utc !== before;
        index = r.index;
        if (changed) version++;
      }
    } catch (e) {
      problem = errText(e);
    } finally {
      refreshing = false;
    }
  }

  // 0.24 pull to refresh: asks the PC; off or elsewhere: a short toast, the last numbers stay
  async function pull() {
    await refresh();
    if (problem) toast(t("phone.qol.pull.offline"));
  }

  const source = cacheSource(getIndex);

  onMount(() => {
    // real icons come from the PC (its apps, this phone's apps, sites), cached on the phone
    if (inApp()) setIconSource((q) => statsIcons(q));
    // the first screen comes from the cache; then the PC is asked in the background
    getIndex(false).then(() => { if (index && !asked) refresh(); });
  });
</script>

<PullRefresh onrefresh={pull}>
<div data-screen="stats" data-version={version}>
  {#key version}
    <StatsPage {source} {onepisode}>
      {#snippet banner(_page: Page | null)}
        {#if index}
          <p class="st-asof hint" role="status" data-testid="stats-asof">
            <span>{t("phone.stats.as_of", { when: fmtWhen(index.generated_utc) })}</span>
            <button type="button" class="chip quiet" data-action="stats-refresh" disabled={refreshing} onclick={refresh}>{refreshing ? t("phone.syncing") : t("phone.stats.refresh")}</button>
          </p>
          {#if problem}<p class="hint note" data-testid="stats-offline">{t("phone.stats.offline")}</p>{/if}
        {/if}
      {/snippet}
    </StatsPage>
  {/key}
</div>
</PullRefresh>

<style>
  .st-asof { display: flex; align-items: center; justify-content: space-between; gap: 8px; margin: 10px 0 0; }
</style>
