<script lang="ts">
  // "PipeStory 0.10.1 is ready — What's new · Install & restart · Later" (0.10). Shown
  // above every page while a newer version is known; installing waits for a running
  // episode build and stops the recorder first (src-tauri/src/updates.rs).
  import Icon from "./Icon.svelte";
  import NoteLine from "./NoteLine.svelte";
  import { t, tm } from "./i18n.svelte";
  import { bannerVisible, installNow, later, upd } from "./update-state.svelte";
  import { mb, noteLines, notesFor, percent } from "./updates";

  let { page }: { page: () => string } = $props();
  const s = $derived(upd.status);
  const pct = $derived(percent(upd.progress));
</script>

{#if bannerVisible(s) || upd.progress}
  {@const v = s?.available}
  <div class="upbanner" role="region" aria-label={t("ui.updates.title")} data-testid="update-banner">
    <div class="row">
      <Icon name="sync" size="sm" />
      <p class="msg">
        {#if upd.progress?.stage === "download"}
          {t("ui.updates.downloading", { version: v?.version ?? "" })}{#if pct !== null} · {pct}% ({mb(upd.progress.received)} / {mb(upd.progress.total)} MB){/if}
        {:else if upd.progress?.stage === "waiting_build"}
          {t("ui.updates.waiting_build")}
        {:else if upd.progress?.stage === "stopping"}
          {t("ui.updates.stopping")}
        {:else if upd.progress?.stage === "installing"}
          {t("ui.updates.installing", { version: v?.version ?? "" })}
        {:else if upd.progress}
          {t("ui.updates.preparing")}
        {:else}
          <b>{t("ui.updates.ready", { version: v?.version ?? "" })}</b>
        {/if}
      </p>
      {#if !upd.progress}
        <button type="button" class="linkish" data-action="update-notes" aria-expanded={upd.notesOpen} onclick={() => (upd.notesOpen = !upd.notesOpen)}>{t("ui.updates.whats_new")}</button>
        <button type="button" class="btn small primary" data-action="update-install" onclick={() => installNow(page())}>{t("ui.updates.install")}</button>
        <button type="button" class="btn small" data-action="update-later" onclick={() => later()}>{t("ui.updates.later")}</button>
      {/if}
    </div>
    {#if pct !== null}<div class="bar" role="progressbar" aria-valuenow={pct} aria-valuemin={0} aria-valuemax={100}><i style="width:{pct}%"></i></div>{/if}
    {#if upd.error}<p class="err" role="alert" data-testid="update-error">{tm(upd.error)}</p>{/if}
    {#if upd.notesOpen && v && !upd.progress}
      <div class="notes" data-testid="update-notes">
        <h3>{t("ui.updates.notes_title", { version: v.version })}</h3>
        <ul>{#each noteLines(notesFor(v)) as l, i (i)}<li><NoteLine line={l} /></li>{/each}</ul>
        <p class="hint">{t("ui.updates.keeps")}</p>
        {#if v.url}<p class="hint"><a href={v.url} target="_blank" rel="noreferrer">{t("ui.updates.release_page")}</a></p>{/if}
      </div>
    {/if}
  </div>
{/if}

<style>
  .upbanner { margin: 12px auto 0; max-width: 1040px; width: calc(100% - 32px); border: 1px solid var(--rule-2); background: var(--accent-soft); border-radius: 12px; padding: 10px 14px; font-size: 14px; }
  .row { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; color: var(--ink); }
  .msg { margin: 0; flex: 1 1 220px; min-width: 0; }
  .bar { height: 4px; background: var(--rule); border-radius: 4px; margin-top: 8px; overflow: hidden; }
  .bar i { display: block; height: 100%; background: var(--rail); }
  .err { margin: 8px 0 0; color: var(--a-3); }
  .notes { margin-top: 10px; border-top: 1px solid var(--rule); padding-top: 8px; }
  .notes h3 { font-size: 14px; margin: 0 0 4px; }
  .notes ul { margin: 0 0 6px; padding-left: 18px; }
  .notes li { margin: 2px 0; }
  .linkish { background: none; border: 0; color: var(--rail); text-decoration: underline; cursor: pointer; padding: 0 4px; font: inherit; }
</style>
