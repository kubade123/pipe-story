<script lang="ts">
  // Meme card (PRD F1): the moment's picture with top/bottom text, drawn as SVG and turned into a PNG on
  // this PC (like the poster). The words are the storyteller's (fact-checked by the pipeline, template
  // words as the fallback) and can be edited. A screenshot whose stored text has anything private
  // (emails, numbers, keys) is never shown: the card gets a plain background instead.
  import { onMount } from "svelte";
  import PhotoFace from "./PhotoFace.svelte";
  import { msg, t, tm, type Msg } from "./i18n.svelte";
  import { MEME_H, MEME_W, memeLines, memeReady, memeText, pickMemePhoto } from "./meme";
  import { photoSrc } from "./photos";
  import { svgToPng } from "./poster";
  import type { Moment, Photo } from "./types";

  let { moment, canSave = true }: { moment: Moment; canSave?: boolean } = $props();

  let top = $state("");
  let bottom = $state("");
  let source: "narrator" | "template" | "" = $state("");
  let src: string | null = $state(null);
  let photo: Photo | null = $state(null);
  let plain = $state(false);
  let busy = $state(false);
  let status: Msg | string | null = $state(null);
  let box: HTMLElement | undefined = $state();
  const uid = $derived(`meme-${moment.moment_id}`);
  const T = $derived(memeLines(top));
  const B = $derived(memeLines(bottom));

  async function load(fresh = false) {
    busy = true;
    status = msg("ui.moments.meme.writing");
    try {
      const { momentMeme } = await import("./api");
      const r = await momentMeme(moment.moment_id, fresh);
      if (!r.ok) throw new Error(r.message ?? "");
      top = r.top ?? "";
      bottom = r.bottom ?? "";
      source = r.source ?? "";
      const photos = moment.media.flatMap((x) => (x.type === "photo" ? [x.photo] : []));
      const hasImage = photos.some((p) => p.image);
      photo = pickMemePhoto(photos, r.photos ?? {});
      plain = hasImage && !photo;
      src = null;
      const hit = photo ? photoSrc(moment.story_date, photo) : null;
      if (hit) src = await hit.catch(() => null);
      status = null;
    } catch (e) {
      status = msg("ui.moments.meme.failed", { error: String((e as Error).message ?? e) });
    } finally {
      busy = false;
    }
  }
  onMount(() => { load(); });

  async function png(): Promise<string | null> {
    const svg = box?.querySelector("svg");
    return svg ? svgToPng(svg as SVGSVGElement, 1080) : null;
  }
  async function save() {
    if (busy || !memeReady(top, bottom)) return;
    busy = true;
    status = msg("ui.moments.meme.saving");
    try {
      const data = await png();
      const { memeSave } = await import("./api");
      const r = data ? await memeSave(moment.moment_id, data) : { ok: false, message: "" };
      status = r.ok ? msg("ui.moments.meme.saved", { path: r.path ?? "" }) : msg("ui.moments.meme.failed", { error: r.message ?? "" });
    } catch (e) {
      status = msg("ui.moments.meme.failed", { error: String((e as Error).message ?? e) });
    } finally {
      busy = false;
    }
  }
  async function copy() {
    if (busy || !memeReady(top, bottom)) return;
    busy = true;
    try {
      const data = await png();
      if (!data) throw new Error("");
      const blob = await (await fetch(data)).blob();
      await navigator.clipboard.write([new ClipboardItem({ "image/png": blob })]);
      status = msg("ui.moments.meme.copied");
    } catch (e) {
      status = msg("ui.moments.meme.failed", { error: String((e as Error).message ?? e) });
    } finally {
      busy = false;
    }
  }
</script>

<section class="meme" data-testid="meme" aria-label={t("ui.moments.meme.title")}>
  <div class="art" bind:this={box}>
    <svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {MEME_W} {MEME_H}" width="100%" role="img" aria-label="{memeText(top)} {memeText(bottom)}" style="display:block" data-testid="meme-svg">
      <defs><clipPath id="{uid}-clip"><rect width={MEME_W} height={MEME_H} /></clipPath>
        <linearGradient id="{uid}-bg" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#2b3b44" /><stop offset="1" stop-color="#7a4a63" /></linearGradient></defs>
      <g clip-path="url(#{uid}-clip)">
        <rect width={MEME_W} height={MEME_H} fill="url(#{uid}-bg)" />
        {#if src}<image href={src} width={MEME_W} height={MEME_H} preserveAspectRatio="xMidYMid slice" />{/if}
        <g font-family="Impact, 'Arial Black', 'Helvetica Neue', Arial, sans-serif" font-weight="900" text-anchor="middle" fill="#fff" stroke="#000" stroke-linejoin="round" paint-order="stroke">
          {#each T.lines as ln, i (i)}
            <text x={MEME_W / 2} y={30 + T.size * 0.9 + i * T.size * 1.05} font-size={T.size} stroke-width={T.size / 7}>{ln}</text>
          {/each}
          {#each B.lines as ln, i (i)}
            <text x={MEME_W / 2} y={MEME_H - 30 - (B.lines.length - 1 - i) * B.size * 1.05 - B.size * 0.12} font-size={B.size} stroke-width={B.size / 7}>{ln}</text>
          {/each}
        </g>
      </g>
    </svg>
  </div>
  <div class="side">
    <label>{t("ui.moments.meme.top")}<input type="text" bind:value={top} maxlength="120" data-testid="meme-top" /></label>
    <label>{t("ui.moments.meme.bottom")}<input type="text" bind:value={bottom} maxlength="120" data-testid="meme-bottom" /></label>
    {#if plain}<p class="note" data-testid="meme-plain">{t("ui.moments.meme.plain")}</p>{/if}
    {#if source === "template"}<p class="note">{t("ui.moments.meme.template")}</p>{/if}
    <div class="row">
      {#if canSave}<button type="button" class="btn" disabled={busy || !memeReady(top, bottom)} onclick={save} data-testid="meme-save">{t("ui.moments.meme.save")}</button>{/if}
      <button type="button" class="btn" disabled={busy || !memeReady(top, bottom)} onclick={copy} data-testid="meme-copy">{t("ui.moments.meme.copy")}</button>
      <button type="button" class="btn ghost" disabled={busy} onclick={() => load(true)} data-testid="meme-again">{t("ui.moments.meme.again")}</button>
    </div>
    {#if status}<p class="status" role="status" data-testid="meme-status">{tm(status)}</p>{/if}
  </div>
</section>

<style>
  .meme { display: grid; grid-template-columns: minmax(0, 340px) minmax(0, 1fr); gap: 16px; align-items: start; margin-top: 12px; }
  .art { border-radius: 8px; overflow: hidden; box-shadow: 0 6px 22px rgba(0, 0, 0, .28); background: var(--bg-3); }
  .side { display: flex; flex-direction: column; gap: 10px; }
  label { display: flex; flex-direction: column; gap: 4px; font-size: 12.5px; color: var(--ink-2); }
  input { font: inherit; font-size: 14px; padding: 7px 9px; border: 1px solid var(--rule-2); border-radius: 8px; background: var(--paper); color: var(--ink); }
  .row { display: flex; flex-wrap: wrap; gap: 8px; }
  .btn { font: inherit; font-size: 13px; border: 1px solid var(--rule-2); border-radius: 999px; padding: 6px 14px; background: var(--paper); color: var(--ink); cursor: pointer; }
  .btn.ghost { color: var(--ink-2); }
  .btn:disabled { opacity: .55; cursor: default; }
  .note, .status { margin: 0; font-size: 12.5px; color: var(--ink-2); overflow-wrap: anywhere; }
  @media (max-width: 640px) { .meme { grid-template-columns: 1fr; } }
</style>
