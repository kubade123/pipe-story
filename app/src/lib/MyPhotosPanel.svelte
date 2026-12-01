<script lang="ts">
  // 0.13 "Your pictures" on an episode (the PC app): Add photo (file picker), the
  // drop / paste hint, pictures that have no act to sit next to, and the day's
  // Xbox Game Bar screenshots as "Add to episode?" suggestions (nothing is added
  // without a click). The pictures themselves sit next to their acts.
  import type { Snippet } from "svelte";
  import { t } from "./i18n.svelte";
  import { hhmm, PICTURE_TYPES } from "./photos";
  import type { MyPhotos } from "./types";

  let {
    data,
    busy = false,
    status = "",
    error = "",
    captioned = false,
    onfiles,
    onsuggest,
    ondismiss,
    onrewrite,
    loose,
  }: {
    data: MyPhotos;
    busy?: boolean;
    status?: string;
    error?: string;
    /** a caption changed since the story was written */
    captioned?: boolean;
    onfiles: (files: File[]) => void;
    onsuggest: (name: string) => void;
    ondismiss: (name: string) => void;
    onrewrite?: () => void;
    /** pictures without an act (rendered by the episode) */
    loose?: Snippet;
  } = $props();

  let picker: HTMLInputElement | undefined = $state();
  const full = $derived(data.photos.length >= data.max);
</script>

<section class="mine" aria-labelledby="mine-h" data-testid="my-photos">
  <div class="head">
    <h3 id="mine-h">{t("ui.photos.title")}</h3>
    <span class="count">{t("ui.photos.count", { n: data.photos.length, max: data.max })}</span>
    <span class="gap"></span>
    <button type="button" class="btn" data-action="add-photo" disabled={busy || full} onclick={() => picker?.click()}>{t("ui.photos.add")}</button>
    <input bind:this={picker} type="file" accept={PICTURE_TYPES.join(",")} multiple hidden
      onchange={(e) => { const f = [...((e.currentTarget as HTMLInputElement).files ?? [])]; (e.currentTarget as HTMLInputElement).value = ""; if (f.length) onfiles(f); }} />
  </div>
  <p class="hint">{full ? t("ui.photos.full", { max: data.max }) : t("ui.photos.hint")}</p>
  <p class="hint private">{t("ui.photos.private")}</p>
  {#if status || error}<p class="status" class:err={!!error} role={error ? "alert" : "status"}>{error || status}</p>{/if}
  {#if captioned && onrewrite}
    <p class="rewrite">{t("ui.photos.rewrite_hint")} <button type="button" class="btn small" data-action="rewrite" disabled={busy} onclick={onrewrite}>{t("ui.photos.rewrite")}</button></p>
  {/if}
  {@render loose?.()}
  {#if data.suggestions.length && !full}
    <div class="sugg" data-testid="photo-suggestions">
      <h4>{t("ui.photos.gamebar_title")}</h4>
      <p class="hint">{t("ui.photos.gamebar_hint")}</p>
      <ul>
        {#each data.suggestions as s (s.name)}
          <li>
            <div class="thumb">{#if s.thumb}<img src={s.thumb} alt="" />{/if}</div>
            <div class="meta"><b>{t("ui.photos.gamebar_at", { time: hhmm(s.taken_local) })}</b><small title={s.name}>{s.name}</small></div>
            <div class="acts">
              <button type="button" class="btn small primary" data-action="add-suggestion" disabled={busy} onclick={() => onsuggest(s.name)}>{t("ui.photos.add_suggestion")}</button>
              <button type="button" class="btn small" disabled={busy} onclick={() => ondismiss(s.name)}>{t("ui.photos.dismiss")}</button>
            </div>
          </li>
        {/each}
      </ul>
    </div>
  {/if}
</section>

<style>
  .mine { margin: 12px 0 28px; padding: 18px 0; border-top: 1px solid var(--rule); border-bottom: 1px solid var(--rule); display: grid; gap: 8px; }
  .head { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; }
  h3 { margin: 0; font-size: 12px; text-transform: uppercase; letter-spacing: .08em; color: var(--ink-3); font-weight: 600; }
  .count { font-size: 12.5px; color: var(--ink-3); font-variant-numeric: tabular-nums; }
  .gap { flex: 1; }
  .hint { margin: 0; font-size: 13.5px; color: var(--ink-2); }
  .hint.private { color: var(--ink-3); font-size: 12.5px; }
  .status { margin: 0; font-size: 13.5px; color: var(--ink-2); }
  .status.err { color: var(--a-3, #b3261e); }
  .rewrite { margin: 0; font-size: 13.5px; color: var(--ink-2); display: flex; gap: 8px; align-items: center; flex-wrap: wrap; }
  .sugg { margin-top: 10px; display: grid; gap: 6px; }
  h4 { margin: 0; font-size: 14px; font-weight: 600; }
  ul { list-style: none; margin: 4px 0 0; padding: 0; display: grid; gap: 10px; }
  li { display: grid; grid-template-columns: 112px minmax(0, 1fr) auto; gap: 12px; align-items: center; }
  .thumb { width: 112px; aspect-ratio: 16 / 9; background: #111; border-radius: 6px; overflow: hidden; display: grid; place-items: center; }
  .thumb img { width: 100%; height: 100%; object-fit: contain; }
  .meta { display: grid; gap: 2px; min-width: 0; font-size: 13.5px; }
  .meta small { color: var(--ink-3); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .acts { display: flex; gap: 6px; flex-wrap: wrap; justify-content: flex-end; }
  @media (max-width: 560px) {
    li { grid-template-columns: 96px minmax(0, 1fr); }
    .thumb { width: 96px; }
    .acts { grid-column: 1 / -1; justify-content: flex-start; }
  }
</style>
