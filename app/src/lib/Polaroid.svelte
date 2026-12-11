<script lang="ts">
  // A "polaroid" for one act: a generated snapshot card (M3), a chosen screenshot (M5)
  // or one of the owner's own pictures (0.13). It sits straight in the reading column;
  // a click or tap opens the full-screen viewer. The owner's pictures can be captioned,
  // moved to another act (drag, or the Move menu) and removed.
  import { onMount } from "svelte";
  import PhotoFace from "./PhotoFace.svelte";
  import { t } from "./i18n.svelte";
  import { photoSrc } from "./photos";
  import type { Photo } from "./types";

  let {
    photo,
    tilt = -2,
    date = "",
    onremove,
    onopen,
    acts = [],
    oncaption,
    onmove,
    ondelete,
  }: {
    photo: Photo;
    tilt?: number;
    date?: string;
    onremove?: (shotId: string) => void;
    onopen?: () => void;
    /** the episode's acts (for Move): beat_id and a label */
    acts?: { beat_id: string; label: string }[];
    oncaption?: (photoId: string, text: string) => Promise<void> | void;
    onmove?: (photoId: string, beat: string | null) => void;
    ondelete?: (photoId: string) => void;
  } = $props();

  let src: string | null = $state(null);
  let failed = $state(false);
  let confirming = $state(false);
  let editing = $state(false);
  let draft = $state("");
  let input: HTMLInputElement | undefined = $state();
  function load() {
    failed = false;
    photoSrc(date, photo, "thumb")?.then((u) => (src = u)).catch(() => (failed = true));
  }
  onMount(load);

  const mine = $derived(photo.kind === "mine" && !!photo.photo_id);
  const caption = $derived(photo.caption || (mine ? t("ui.photos.untitled", { time: photo.time }) : ""));
  const label = $derived(`${caption}${photo.lines.length ? ": " + photo.lines.map((l) => l.label).join(", ") : ""}`);

  function edit() {
    draft = photo.caption;
    editing = true;
    queueMicrotask(() => input?.focus());
  }
  async function saveCaption(e?: Event) {
    e?.preventDefault();
    await oncaption?.(photo.photo_id!, draft);
    editing = false;
  }
  function dragStart(e: DragEvent) {
    if (!mine || !e.dataTransfer) return;
    e.dataTransfer.setData("application/x-pipestory-photo", photo.photo_id!);
    e.dataTransfer.effectAllowed = "move";
  }
</script>

<figure class="polaroid drop" class:mine style="--tilt:{tilt}deg" data-kind={photo.kind} data-testid="polaroid" data-photo={photo.photo_id ?? null}
  draggable={mine && !!onmove ? "true" : undefined} ondragstart={dragStart}>
  <button type="button" class="open" data-action="open-photo" aria-label={t("ui.viewer.open", { caption: label })} onclick={() => onopen?.()} disabled={!onopen}>
    <PhotoFace {photo} {src} {failed} />
  </button>
  {#if failed}<button type="button" class="mini retry" data-action="retry-photo" onclick={load}>{t("ui.polaroid.retry")}</button>{/if}
  {#if photo.kind === "shot" && photo.shot_id && onremove}
    <button type="button" class="remove" onclick={() => (confirming ? onremove?.(photo.shot_id!) : (confirming = true))}>
      {confirming ? t("ui.polaroid.confirm") : t("ui.polaroid.remove")}
    </button>
  {/if}
  {#if editing}
    <form class="capedit" onsubmit={saveCaption}>
      <input bind:this={input} bind:value={draft} maxlength="140" aria-label={t("ui.photos.caption_label")} placeholder={t("ui.photos.caption_placeholder")}
        onkeydown={(e) => { if (e.key === "Escape") { e.stopPropagation(); editing = false; } }} />
      <div class="row"><button type="submit" class="mini primary">{t("ui.photos.save")}</button><button type="button" class="mini" onclick={() => (editing = false)}>{t("ui.photos.cancel")}</button></div>
    </form>
  {:else}
    <figcaption class:untitled={mine && !photo.caption}>{caption}</figcaption>
  {/if}
  {#if mine && (oncaption || onmove || ondelete)}
    <div class="tools">
      {#if oncaption && !editing}<button type="button" class="mini" data-action="caption" onclick={edit}>{photo.caption ? t("ui.photos.edit_caption") : t("ui.photos.add_caption")}</button>{/if}
      {#if onmove && acts.length > 1}
        <select class="mini" aria-label={t("ui.photos.move_label")} value={photo.beat_id} onchange={(e) => onmove?.(photo.photo_id!, (e.currentTarget as HTMLSelectElement).value || null)}>
          {#each acts as a (a.beat_id)}<option value={a.beat_id}>{a.label}</option>{/each}
        </select>
      {/if}
      {#if ondelete}
        <button type="button" class="mini danger" data-action="delete-photo" onclick={() => (confirming ? ondelete?.(photo.photo_id!) : (confirming = true))}>
          {confirming ? t("ui.polaroid.confirm") : t("ui.polaroid.remove")}
        </button>
      {/if}
    </div>
  {/if}
</figure>

<style>
  .open { display: block; width: 100%; padding: 0; margin: 0; border: 0; background: none; cursor: zoom-in; color: inherit; font: inherit; }
  .open:disabled { cursor: default; }
  .open:focus-visible { outline: 2px solid var(--rail); outline-offset: 3px; }
  .remove { position: absolute; top: 18px; right: 18px; font: 600 10px var(--mono); background: rgba(255, 255, 255, .9); color: #22232a;
    border: 1px solid #ccc; border-radius: 999px; padding: 3px 8px; cursor: pointer; opacity: 0; transition: opacity .2s; z-index: 2; }
  .polaroid:hover .remove, .remove:focus-visible, .polaroid:focus-within .remove { opacity: 1; }
  @media (hover: none) { .remove { opacity: 1; } }
  figcaption.untitled { color: var(--ink-3); }
  .tools { display: flex; flex-wrap: wrap; gap: 6px; justify-content: center; padding: 0 0 10px; }
  .mini { min-height: 32px; font: 500 12px/1 var(--sans); color: var(--frame-ink); background: none; border: 1px solid rgba(0, 0, 0, .18); border-radius: 999px; padding: 6px 10px; cursor: pointer; max-width: 100%; }
  select.mini { padding: 5px 6px; min-height: 32px; max-width: 150px; text-overflow: ellipsis; }
  .retry { display: block; margin: 6px auto 0; }
  .mini.primary { background: var(--rail); border-color: var(--rail); color: #fff; }
  .mini.danger { color: #b3261e; }
  .capedit { display: grid; gap: 6px; padding: 10px 2px 10px; }
  .capedit input { width: 100%; font: 600 18px/1.2 var(--hand); padding: 6px 8px; border: 1px solid rgba(0, 0, 0, .25); border-radius: 6px; background: #fff; color: #22232a; }
  .capedit .row { display: flex; gap: 6px; justify-content: center; }
</style>
