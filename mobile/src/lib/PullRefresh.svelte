<script lang="ts">
  // 0.24 pull to refresh: drag the list down from the top, let go, and `onrefresh` runs. It never
  // blocks: the screen stays usable while it works, and a PC that is off only costs a short toast.
  import type { Snippet } from "svelte";
  import { t } from "$shared/i18n.svelte";
  import { toasts } from "./toast.svelte";

  let { onrefresh, children }: { onrefresh: () => Promise<unknown> | unknown; children: Snippet } = $props();
  const THRESHOLD = 56;
  let pull = $state(0);
  let busy = $state(false);
  let x0 = 0;
  let y0 = -1;

  const top = () => (typeof window === "undefined" ? 0 : window.scrollY);

  function start(e: TouchEvent) {
    y0 = !busy && top() <= 0 && e.touches.length === 1 ? e.touches[0].clientY : -1;
    x0 = e.touches[0]?.clientX ?? 0;
  }
  function move(e: TouchEvent) {
    if (y0 < 0) return;
    const dy = e.touches[0].clientY - y0;
    if (Math.abs(e.touches[0].clientX - x0) > Math.abs(dy) || top() > 0) { y0 = -1; pull = 0; return; } // sideways, or the page scrolled
    pull = dy > 0 ? Math.min(dy * 0.5, 88) : 0;
  }
  async function end() {
    const go = y0 >= 0 && pull >= THRESHOLD;
    y0 = -1;
    pull = 0;
    if (!go) return;
    busy = true;
    try { await onrefresh(); } finally { busy = false; }
  }
</script>

<div class="ptr-wrap" role="presentation" data-testid="pull-refresh" ontouchstart={start} ontouchmove={move} ontouchend={end} ontouchcancel={end}>
  <div class="ptr" class:on={pull > 0 || busy} style:height="{busy ? 32 : pull}px" role="status" aria-live="polite">
    {#if busy}{t("phone.qol.pull.syncing")}{:else if pull >= THRESHOLD}{t("phone.qol.pull.release")}{:else if pull > 0}{t("phone.qol.pull.pull")}{/if}
  </div>
  {@render children()}
</div>
{#if toasts.text}<div class="ptoast" role="status" data-testid="toast">{toasts.text}</div>{/if}

<style>
  .ptr { overflow: hidden; display: flex; align-items: center; justify-content: center; font-size: 13px; color: var(--ink-2); }
  .ptr.on { transition: height 0.12s; }
  .ptoast { position: fixed; left: 16px; right: 16px; bottom: calc(80px + var(--nav-inset)); z-index: 40; margin: 0 auto; max-width: 420px; text-align: center;
    padding: 10px 16px; border-radius: 22px; background: var(--ink); color: var(--paper); font-size: 14px; }
</style>
