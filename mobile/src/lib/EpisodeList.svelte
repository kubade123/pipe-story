<script lang="ts">
  // Home, Library (episodes starred on the PC) and one cast member's episodes: the
  // same feed rows as the desktop, thumbnails drawn from the PC's snapshot cards.
  import { onMount } from "svelte";
  import FeedCard from "$shared/FeedCard.svelte";
  import { eid, episodesWith } from "$shared/feed";
  import type { IndexEntry } from "$shared/types";
  import { episodes, errText, getState, openUsageAccess, toast, type PhoneState } from "./phone";
  import PullRefresh from "./PullRefresh.svelte";
  import { t } from "$shared/i18n.svelte";
  import ReachHelp from "./ReachHelp.svelte";

  let { state: st, onopen, error = "", onstate, library = false, castId = "", onlist }: {
    state: PhoneState; onopen: (date: string) => void; error?: string; onstate: (s: PhoneState) => void;
    library?: boolean; castId?: string; onlist?: (l: IndexEntry[]) => void;
  } = $props();
  let list: IndexEntry[] = $state([]);
  let loading = $state(true);
  let msg = $state("");
  let raw = $state("");

  const rows = $derived(library ? list.filter((e) => e.starred) : castId ? episodesWith(list, castId) : list);
  const castName = $derived(list.flatMap((e) => e.cast ?? []).find((c) => c.cast_id === castId)?.name ?? castId);

  // 0.24 pull to refresh: a sync when the PC answers, else a short toast and the saved copy stays
  async function pull() {
    await load(true);
    if (raw) toast(t("phone.qol.pull.offline"));
  }

  async function load(refresh: boolean) {
    loading = true;
    try {
      const r = await episodes(refresh);
      list = r.episodes;
      onlist?.(list);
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

<PullRefresh onrefresh={pull}>
<section class="screen feedscreen" data-screen={library ? "library" : "episodes"} aria-label={library ? t("ui.nav.library") : t("ui.nav.home")}>
  <div class="row head">
    <h1>{library ? t("ui.nav.library") : castId ? castName : t("ui.nav.home")}</h1>
    <button type="button" class="btn small" data-action="refresh" disabled={loading} onclick={() => load(true)}>{loading ? t("phone.syncing") : t("phone.refresh")}</button>
  </div>
  {#if !st.usage_access && !st.paused && !library}
    <div class="card tint" data-testid="usage-card">
      <b>{t("phone.usage.title")}</b>
      <p class="hint">{t("phone.usage.hint")}</p>
      <button type="button" class="btn" onclick={() => openUsageAccess()}>{t("phone.usage.open")}</button>
    </div>
  {/if}
  {#if msg}<p class="hint err" role="alert">{msg}</p>{/if}
  <ReachHelp message={raw} onretry={loading ? undefined : () => load(true)} />
  {#if error}<p class="err" role="alert">{error}</p>{/if}
  {#if library}<p class="hint">{t("phone.library_hint")}</p>{/if}
  {#if rows.length}
    <div class="eplist">
      {#each rows as e, i (eid(e))}
        <FeedCard {e} starred={!!e.starred} fresh={!library && !castId && i === 0} shots={false} {onopen} />
        {#if e.soul_name}<span class="sr-only" data-testid="soul-byline">{t("ui.episode.told_by", { name: e.soul_name })}</span>{/if}
      {/each}
    </div>
  {:else if !loading}
    <p class="hint">{library ? t("ui.lookback.proud_empty") : t("phone.no_episodes")}</p>
  {/if}
</section>
</PullRefresh>
