<script lang="ts">
  // 0.13 full-screen photo viewer: every photo of the episode in reading order.
  // Zoom with the wheel, a pinch, a double click or + / - / 0; drag (or arrow keys
  // while zoomed) to pan; Left / Right and the buttons for the previous / next photo;
  // Esc or Close to leave. Keyboard focus stays inside and returns to the polaroid.
  // Reduced motion: no transitions (the global rule in app.css).
  import { onMount, tick } from "svelte";
  import PhotoFace from "./PhotoFace.svelte";
  import { t } from "./i18n.svelte";
  import { photoSrc } from "./photos";
  import type { Photo } from "./types";

  let { photos, index = $bindable(0), date, onclose }: { photos: Photo[]; index?: number; date: string; onclose: () => void } = $props();

  const MIN = 1;
  const MAX = 6;
  let scale = $state(1);
  let tx = $state(0);
  let ty = $state(0);
  let src: string | null = $state(null);
  let failed = $state(false);
  let root: HTMLElement | undefined = $state();
  let stage: HTMLElement | undefined = $state();
  let closeBtn: HTMLButtonElement | undefined = $state();

  const photo = $derived(photos[index]);
  const isImage = $derived(photo?.kind === "shot" || photo?.kind === "mine");
  const caption = $derived(photo ? photo.caption || (photo.kind === "mine" ? t("ui.photos.untitled", { time: photo.time }) : photo.time) : "");

  let attempt = $state(0);
  $effect(() => {
    const p = photo;
    void attempt;
    scale = 1; tx = 0; ty = 0; src = null; failed = false;
    if (!p) return;
    const want = photoSrc(date, p);
    want?.then((u) => { if (photos[index] === p) src = u; }).catch(() => { if (photos[index] === p) failed = true; });
  });

  function clampPan() {
    if (scale <= 1 || !stage) { tx = 0; ty = 0; return; }
    const r = stage.getBoundingClientRect();
    const mx = (r.width * (scale - 1)) / 2;
    const my = (r.height * (scale - 1)) / 2;
    tx = Math.max(-mx, Math.min(mx, tx));
    ty = Math.max(-my, Math.min(my, ty));
  }
  /** Zoom to `next`, keeping the point under (cx, cy) where it is. */
  function zoomAt(next: number, cx?: number, cy?: number) {
    next = Math.max(MIN, Math.min(MAX, next));
    if (stage && cx !== undefined && cy !== undefined) {
      const r = stage.getBoundingClientRect();
      const px = cx - (r.left + r.width / 2);
      const py = cy - (r.top + r.height / 2);
      tx = px - ((px - tx) * next) / scale;
      ty = py - ((py - ty) * next) / scale;
    } else {
      tx = (tx * next) / scale;
      ty = (ty * next) / scale;
    }
    scale = next;
    clampPan();
  }
  const go = (d: number) => { if (photos.length > 1) index = (index + d + photos.length) % photos.length; };

  function onwheel(e: WheelEvent) {
    e.preventDefault();
    zoomAt(scale * Math.exp(-e.deltaY * (e.deltaMode === 1 ? 0.05 : 0.0015)), e.clientX, e.clientY);
  }
  function ondblclick(e: MouseEvent) {
    if (scale > 1) zoomAt(1);
    else zoomAt(2.5, e.clientX, e.clientY);
  }

  // pointers: one drags (when zoomed), two pinch
  const pts = new Map<number, { x: number; y: number }>();
  let pinch = 0;
  function down(e: PointerEvent) {
    stage?.setPointerCapture(e.pointerId);
    pts.set(e.pointerId, { x: e.clientX, y: e.clientY });
    if (pts.size === 2) { const [a, b] = [...pts.values()]; pinch = Math.hypot(a.x - b.x, a.y - b.y); }
  }
  function move(e: PointerEvent) {
    const was = pts.get(e.pointerId);
    if (!was) return;
    const now = { x: e.clientX, y: e.clientY };
    pts.set(e.pointerId, now);
    if (pts.size === 2) {
      const [a, b] = [...pts.values()];
      const dist = Math.hypot(a.x - b.x, a.y - b.y);
      if (pinch > 0) zoomAt((scale * dist) / pinch, (a.x + b.x) / 2, (a.y + b.y) / 2);
      pinch = dist;
    } else if (scale > 1) {
      tx += now.x - was.x;
      ty += now.y - was.y;
      clampPan();
    }
  }
  function up(e: PointerEvent) {
    pts.delete(e.pointerId);
    if (pts.size < 2) pinch = 0;
  }
  // a swipe at 1x goes to the next / previous photo
  let swipeX: number | null = null;
  function touchStart(e: TouchEvent) { swipeX = e.touches.length === 1 && scale === 1 ? e.touches[0].clientX : null; }
  function touchEnd(e: TouchEvent) {
    if (swipeX === null || scale !== 1) return;
    const dx = e.changedTouches[0].clientX - swipeX;
    if (Math.abs(dx) > 60) go(dx < 0 ? 1 : -1);
    swipeX = null;
  }

  function onkeydown(e: KeyboardEvent) {
    const k = e.key;
    if (k === "Escape") { e.preventDefault(); onclose(); return; }
    if (k === "Tab") { trap(e); return; }
    if ((e.target as HTMLElement)?.tagName === "SELECT") return;
    if (k === "+" || k === "=") zoomAt(scale * 1.5);
    else if (k === "-" || k === "_") zoomAt(scale / 1.5);
    else if (k === "0") zoomAt(1);
    else if (scale > 1 && ["ArrowLeft", "ArrowRight", "ArrowUp", "ArrowDown"].includes(k)) {
      const step = 60;
      tx += k === "ArrowLeft" ? step : k === "ArrowRight" ? -step : 0;
      ty += k === "ArrowUp" ? step : k === "ArrowDown" ? -step : 0;
      clampPan();
    } else if (k === "ArrowLeft" || k === "PageUp") go(-1);
    else if (k === "ArrowRight" || k === "PageDown") go(1);
    else return;
    e.preventDefault();
  }
  function trap(e: KeyboardEvent) {
    const els = [...(root?.querySelectorAll<HTMLElement>("button:not([disabled])") ?? [])];
    if (!els.length) return;
    const i = els.indexOf(document.activeElement as HTMLElement);
    const n = e.shiftKey ? (i <= 0 ? els.length - 1 : i - 1) : (i === els.length - 1 ? 0 : i + 1);
    e.preventDefault();
    els[n].focus();
  }

  /** The viewer lives directly in <body>: no ancestor's stacking context (the sticky top bar) can cover it. */
  function portal(node: HTMLElement) {
    document.body.appendChild(node);
    return { destroy: () => node.remove() };
  }

  onMount(() => {
    const before = document.activeElement as HTMLElement | null;
    const html = document.documentElement;
    const overflow = html.style.overflow;
    html.style.overflow = "hidden";
    tick().then(() => closeBtn?.focus());
    return () => {
      html.style.overflow = overflow;
      before?.focus?.();
    };
  });
</script>

<div class="viewer" use:portal bind:this={root} role="dialog" aria-modal="true" aria-label={t("ui.viewer.label")} tabindex="-1" {onkeydown} data-testid="viewer">
  <div class="bar">
    <span class="count" aria-live="polite">{t("ui.viewer.count", { n: index + 1, total: photos.length })}</span>
    <span class="gap"></span>
    <button type="button" class="vb" data-action="zoom-out" onclick={() => zoomAt(scale / 1.5)} disabled={scale <= MIN} aria-label={t("ui.viewer.zoom_out")}>−</button>
    <span class="pct" aria-hidden="true">{Math.round(scale * 100)}%</span>
    <button type="button" class="vb" data-action="zoom-in" onclick={() => zoomAt(scale * 1.5)} disabled={scale >= MAX} aria-label={t("ui.viewer.zoom_in")}>+</button>
    <button type="button" class="vb wide" data-action="zoom-reset" onclick={() => zoomAt(1)} disabled={scale === 1}>{t("ui.viewer.fit")}</button>
    <button type="button" class="vb wide" bind:this={closeBtn} data-action="close-viewer" onclick={onclose}>{t("ui.viewer.close")}</button>
  </div>
  <!-- svelte-ignore a11y_no_static_element_interactions -->
  <div class="stage" bind:this={stage} class:zoomed={scale > 1} {onwheel} {ondblclick}
    onpointerdown={down} onpointermove={move} onpointerup={up} onpointercancel={up} ontouchstart={touchStart} ontouchend={touchEnd}>
    {#if photo}
      <div class="frame" style="transform: translate({tx}px, {ty}px) scale({scale})">
        {#if isImage}
          {#if src}<img {src} alt={caption} draggable="false" />{:else if failed}<span class="missing" data-testid="photo-failed">{t("ui.polaroid.missing")} <button type="button" class="vb" data-action="retry-photo" onclick={() => attempt++}>{t("ui.polaroid.retry")}</button></span>{:else}<span class="missing" role="status">{t("ui.polaroid.loading")}</span>{/if}
        {:else}
          <div class="card"><PhotoFace {photo} big /></div>
        {/if}
      </div>
    {/if}
  </div>
  <div class="foot">
    <button type="button" class="vb nav" data-action="prev-photo" onclick={() => go(-1)} disabled={photos.length < 2} aria-label={t("ui.viewer.prev")}>‹</button>
    <p class="cap">{caption}{#if photo?.time && photo.caption}<small> · {photo.time}</small>{/if}</p>
    <button type="button" class="vb nav" data-action="next-photo" onclick={() => go(1)} disabled={photos.length < 2} aria-label={t("ui.viewer.next")}>›</button>
  </div>
  <p class="hint">{t("ui.viewer.hint")}</p>
</div>

<style>
  .viewer { position: fixed; inset: 0; z-index: 1000; background: #0b0c0f; color: #f3f1ea; display: grid; grid-template-rows: auto minmax(0, 1fr) auto auto; outline: none; }
  .bar { display: flex; align-items: center; gap: 6px; padding: 10px 12px; }
  .gap { flex: 1; }
  .count, .pct { font: 500 13px/1 var(--sans); color: #c9c6bd; font-variant-numeric: tabular-nums; }
  .pct { min-width: 44px; text-align: center; }
  .vb { min-width: 40px; height: 40px; border-radius: 999px; border: 1px solid rgba(255, 255, 255, .22); background: rgba(255, 255, 255, .08); color: #f3f1ea;
    font: 600 18px/1 var(--sans); cursor: pointer; display: inline-grid; place-items: center; padding: 0 12px; }
  .vb.wide { font-size: 13.5px; font-weight: 500; }
  .vb:hover:not(:disabled) { background: rgba(255, 255, 255, .18); }
  .vb:disabled { opacity: .35; cursor: default; }
  .vb:focus-visible { outline: 2px solid #efbb45; outline-offset: 2px; }
  .stage { position: relative; overflow: hidden; display: grid; place-items: center; touch-action: none; cursor: zoom-in; user-select: none; }
  .stage.zoomed { cursor: grab; }
  .stage.zoomed:active { cursor: grabbing; }
  .frame { width: 100%; height: 100%; display: grid; place-items: center; transform-origin: center; transition: transform .12s ease-out; padding: 8px 16px; box-sizing: border-box; }
  .frame img { max-width: 100%; max-height: 100%; object-fit: contain; display: block; box-shadow: 0 10px 40px rgba(0, 0, 0, .5); }
  .card { width: min(100%, 72vh); background: var(--frame, #fbfaf6); padding: 12px; box-sizing: border-box; }
  .missing { font: 500 13px var(--mono); color: #aaa; }
  .foot { display: grid; grid-template-columns: auto minmax(0, 1fr) auto; align-items: center; gap: 12px; padding: 8px 12px 4px; }
  .nav { width: 48px; height: 48px; font-size: 26px; }
  .cap { margin: 0; text-align: center; font: 600 24px/1.2 var(--hand); overflow-wrap: anywhere; }
  .cap small { font: 400 13px var(--sans); color: #c9c6bd; }
  .hint { margin: 0; padding: 0 16px 12px; text-align: center; font: 400 12px/1.4 var(--sans); color: #9d9a90; }
  @media (max-width: 560px) {
    .bar { padding: 8px; gap: 4px; }
    .pct, .hint { display: none; }
    .vb { min-width: 44px; height: 44px; padding: 0 10px; }
    .cap { font-size: 20px; }
    .frame { padding: 4px; }
  }
</style>
