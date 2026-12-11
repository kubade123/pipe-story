<script lang="ts">
  // "Prediksi kemarin": how yesterday's prediction did against the data (kebukti / meleset /
  // ga bisa dicek) and the running score, narrator vs you. Light on purpose: one line, no lecture.
  import { onMount } from "svelte";
  import { tl } from "./i18n.svelte";
  import type { FeedbackSource, FeedbackView } from "./bets";
  import { desktopFeedback } from "./feedback";

  let { date, storyLang = null, source = desktopFeedback }: { date: string; storyLang?: string | null; source?: FeedbackSource } = $props();
  const S = $derived(tl(storyLang));
  let r = $state<FeedbackView | null>(null);

  onMount(() => {
    Promise.resolve().then(() => source.read(date)).then((x) => (r = x)).catch(() => (r = null));
  });
  const y = $derived(r?.yesterday ?? null);
  const sc = $derived(r?.score ?? null);
  const hasScore = $derived(!!sc && sc.narrator.of > 0);
</script>

{#if y || hasScore}
  <aside class="bety" data-testid="bet-yesterday" aria-label={S("ui.bets.yesterday")}>
    {#if y}
      <h3>{S("ui.bets.yesterday")}: <span class="v" data-verdict={y.verdict}>{S(`ui.bets.${y.verdict}`)}</span></h3>
      <p class="pred">{y.prediction}</p>
      {#if y.you_right != null}<p class="you" data-testid="bet-you">{y.you_right ? S("ui.bets.you_right") : S("ui.bets.you_wrong")}</p>{/if}
    {/if}
    {#if hasScore && sc}
      <p class="score" data-testid="bet-score">
        <span>{S("ui.bets.score_line", { who: S("ui.bets.narrator"), hit: sc.narrator.hit, of: sc.narrator.of })}</span>
        {#if sc.you.of > 0}<span>{S("ui.bets.score_line", { who: S("ui.bets.you"), hit: sc.you.right, of: sc.you.of })}</span>{/if}
      </p>
    {/if}
  </aside>
{/if}

<style>
  .bety { margin: 28px 0; padding: 14px 18px; border-left: 3px solid var(--rail); background: var(--bg-2); border-radius: 0 10px 10px 0; }
  h3 { font-size: 14px; margin: 0 0 6px; font-weight: 600; }
  .v { font-weight: 700; }
  .v[data-verdict="hit"] { color: var(--rail); }
  .v[data-verdict="unknown"] { color: var(--ink-2); font-weight: 500; }
  .pred { margin: 0; font-size: 14.5px; color: var(--ink-2); font-style: italic; overflow-wrap: anywhere; }
  .you { margin: 6px 0 0; font-size: 13.5px; }
  .score { margin: 8px 0 0; display: flex; gap: 14px; font-size: 13px; color: var(--ink-2); font-variant-numeric: tabular-nums; }
</style>
