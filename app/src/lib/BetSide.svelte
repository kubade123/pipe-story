<script lang="ts">
  // Under the prediction: take a side ("setuju / ga setuju"). Only a prediction the data can
  // settle gets the buttons; tomorrow's episode says who was right.
  import { onMount } from "svelte";
  import { betsShow, betsSide } from "./api";
  import { tl } from "./i18n.svelte";
  import type { Side } from "./bets";

  let { date, storyLang = null }: { date: string; storyLang?: string | null } = $props();
  const S = $derived(tl(storyLang));
  let checkable = $state(false);
  let side: Side | null = $state(null);

  onMount(() => {
    Promise.resolve().then(() => betsShow(date)).then((r) => { checkable = r.own.checkable; side = r.own.side; }).catch(() => (checkable = false));
  });
  async function pick(s: Side) {
    const next = side === s ? null : s;  // tap again to take it back
    side = next;
    try { await betsSide(date, next ?? "none"); } catch { /* the tap stays; the next load shows the saved side */ }
  }
</script>

{#if checkable}
  <div class="betside" data-testid="bet-side" role="group" aria-label={S("ui.bets.prompt")}>
    <span class="q">{S("ui.bets.prompt")}</span>
    {#each ["agree", "disagree"] as const as s (s)}
      <button type="button" class="chip" class:on={side === s} aria-pressed={side === s} data-testid="bet-{s}" onclick={() => pick(s)}>{S(`ui.bets.${s}`)}</button>
    {/each}
  </div>
{/if}

<style>
  .betside { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; margin-top: 10px; }
  .q { font-size: 13px; color: var(--ink-2); margin-right: 2px; }
  .chip { font: inherit; font-size: 13px; padding: 4px 12px; border-radius: 999px; border: 1px solid var(--rule); background: transparent; color: var(--ink); cursor: pointer; }
  .chip:hover { background: var(--bg-2); }
  .chip.on { background: var(--rail); border-color: var(--rail); color: var(--bg, #fff); }
  .chip:focus-visible { outline: 2px solid var(--rail); outline-offset: 2px; }
</style>
