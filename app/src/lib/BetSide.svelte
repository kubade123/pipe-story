<script lang="ts">
  // Under the prediction: take a side ("setuju / ga setuju"). Only a prediction the data can
  // settle gets the buttons; tomorrow's episode says who was right.
  import { onMount } from "svelte";
  import { tl } from "./i18n.svelte";
  import type { FeedbackSource, FeedbackView, Side } from "./bets";
  import { desktopFeedback } from "./feedback";

  let { date, storyLang = null, source = desktopFeedback }: { date: string; storyLang?: string | null; source?: FeedbackSource } = $props();
  const S = $derived(tl(storyLang));
  let v = $state<FeedbackView | null>(null);
  const checkable = $derived(!!v?.checkable);
  const side = $derived(v?.side ?? null);

  onMount(() => {
    Promise.resolve().then(() => source.read(date)).then((r) => (v = r)).catch(() => (v = null));
  });
  async function pick(s: Side) {
    const next = side === s ? "none" : s;  // tap again to take it back
    try { v = await source.side(date, next); } catch { /* nothing changed; the screen keeps what it had */ }
  }
</script>

{#if checkable}
  <div class="betside" data-testid="bet-side" role="group" aria-label={S("ui.bets.prompt")}>
    <span class="q">{S("ui.bets.prompt")}</span>
    {#each ["agree", "disagree"] as const as s (s)}
      <button type="button" class="chip" class:on={side === s} aria-pressed={side === s} data-testid="bet-{s}" onclick={() => pick(s)}>{S(`ui.bets.${s}`)}</button>
    {/each}
    {#if v?.pending}<span class="wait" data-testid="bet-pending">{S("ui.bets.waiting")}</span>{/if}
  </div>
{/if}

<style>
  .betside { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; margin-top: 10px; }
  .q { font-size: 13px; color: var(--ink-2); margin-right: 2px; }
  .chip { font: inherit; font-size: 13px; padding: 4px 12px; border-radius: 999px; border: 1px solid var(--rule); background: transparent; color: var(--ink); cursor: pointer; }
  .chip:hover { background: var(--bg-2); }
  .chip.on { background: var(--rail); border-color: var(--rail); color: var(--bg, #fff); }
  .wait { font-size: 12px; color: var(--ink-2); }
  .chip:focus-visible { outline: 2px solid var(--rail); outline-offset: 2px; }
</style>
