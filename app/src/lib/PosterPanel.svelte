<script lang="ts">
  // The poster at the top of an episode (0.25): compact, can be collapsed (remembered), with
  // "Save poster" (a PNG in the exports folder; the phone only shows it). An episode from before
  // 0.25 gets its genre computed on open by the pipeline (no LLM).
  import { onMount } from "svelte";
  import Icon from "./Icon.svelte";
  import Poster from "./Poster.svelte";
  import { msg, t, tl, tm, type Msg } from "./i18n.svelte";
  import { photoSrc } from "./photos";
  import { asGenre, svgToPng } from "./poster";
  import type { Episode, Poster as PosterData } from "./types";

  let { episode, canSave = true }: { episode: Episode; canSave?: boolean } = $props();
  const S = $derived(tl(episode.language ?? "en"));
  const KEY = "pipestory.poster.collapsed";
  let collapsed = $state(false);
  let computed: PosterData | null = $state(null);
  let src: string | null = $state(null);
  let status: Msg | null = $state(null);
  let busy = $state(false);
  let box: HTMLElement | undefined = $state();
  const eid = $derived(episode.episode_id ?? episode.story_date);
  const poster = $derived(asGenre(episode.poster?.genre) ? episode.poster! : computed);

  onMount(() => {
    try { collapsed = localStorage.getItem(KEY) === "1"; } catch { /* no storage: expanded */ }
  });
  // an older episode: the pipeline picks its genre now (desktop app only; the phone gets it with the list)
  $effect(() => {
    if (episode.poster || computed || !canSave) return;
    const id = eid;
    import("./api").then((api) => (api.inTauri?.() ? api.posterEnsure(id) : null)).then((r) => { if (r?.ok && r.poster && id === eid) computed = r.poster; }).catch(() => null);
  });
  // background: the day's chosen screenshot, else one of the owner's own pictures
  $effect(() => {
    const ph = (episode.photos ?? []).find((p) => p.kind === "shot" && p.image) ?? (episode.photos ?? []).find((p) => p.kind === "mine" && p.image);
    src = null;
    const hit = ph ? photoSrc(episode.story_date, ph) : null;
    let live = true;
    hit?.then((u) => { if (live) src = u; }).catch(() => null);
    return () => { live = false; };
  });

  function toggle() {
    collapsed = !collapsed;
    try { localStorage.setItem(KEY, collapsed ? "1" : "0"); } catch { /* fine */ }
  }
  async function save() {
    const svg = box?.querySelector("svg");
    if (!svg || busy) return;
    busy = true;
    status = msg("ui.poster.saving");
    try {
      const { posterSave } = await import("./api");
      const r = await posterSave(eid, await svgToPng(svg as SVGSVGElement));
      status = r.ok ? msg("ui.poster.saved", { path: r.path ?? "" }) : msg("ui.poster.save_failed", { error: r.message ?? "" });
    } catch (e) {
      status = msg("ui.poster.save_failed", { error: String((e as Error).message ?? e) });
    } finally {
      busy = false;
    }
  }
</script>

{#if poster}
  <section class="poster-panel" class:collapsed data-testid="poster-panel" aria-label={t("ui.poster.label")}>
    <div class="bar">
      <button type="button" class="tog" aria-expanded={!collapsed} onclick={toggle} data-testid="poster-toggle">
        <Icon name={collapsed ? "chev" : "down"} size="xs" />
        <span>{collapsed ? t("ui.poster.show") : t("ui.poster.hide")}</span>
        {#if collapsed}<span class="g">· {S(`ui.poster.genre.${poster.genre}`)}</span>{/if}
      </button>
      {#if !collapsed && canSave}
        <button type="button" class="save" disabled={busy} onclick={save} data-testid="poster-save">{t("ui.poster.save")}</button>
      {/if}
    </div>
    {#if !collapsed}
      <div class="art" bind:this={box}>
        <Poster {poster} title={episode.title} episodeNo={episode.episode_no} dateLabel={episode.date_label}
          cast={episode.cast} {src} lang={episode.language ?? "en"} uid="ep-{eid}" />
      </div>
      {#if status}<p class="status" role="status" data-testid="poster-status">{tm(status)}</p>{/if}
    {/if}
  </section>
{/if}

<style>
  .poster-panel { margin: 0 0 20px; }
  .bar { display: flex; align-items: center; justify-content: space-between; gap: 12px; }
  .tog, .save { background: none; border: 0; padding: 4px 0; font: inherit; font-size: 13px; color: var(--ink-3); cursor: pointer; display: inline-flex; gap: 6px; align-items: center; }
  .tog:hover, .save:hover { color: var(--ink); }
  .save { border: 1px solid var(--rule-2); border-radius: 999px; padding: 4px 12px; color: var(--ink-2); }
  .save:disabled { opacity: .6; cursor: default; }
  .art { width: min(100%, 250px); margin-top: 8px; border-radius: 6px; overflow: hidden; box-shadow: 0 6px 22px rgba(0, 0, 0, .28); }
  .status { font-size: 12.5px; color: var(--ink-3); margin: 8px 0 0; overflow-wrap: anywhere; }
</style>
