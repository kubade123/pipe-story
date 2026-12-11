<script lang="ts">
  // Stats: the running prediction score (narrator vs you) and the "Kerasa kayak hari gua?" tally.
  import { onMount } from "svelte";
  import { betsShow, ratingSummary } from "./api";
  import { t } from "./i18n.svelte";
  import type { BetScore, RatingSummary } from "./bets";

  let { today = "today" }: { today?: string } = $props();
  let score: BetScore | null = $state(null);
  let sum: RatingSummary | null = $state(null);

  onMount(() => {
    Promise.resolve().then(() => betsShow(today)).then((r) => (score = r.score)).catch(() => (score = null));
    Promise.resolve().then(() => ratingSummary()).then((r) => (sum = r)).catch(() => (sum = null));
  });
  const pct = (n: number, of: number) => (of ? Math.round((100 * n) / of) : 0);
</script>

<section class="block bets" aria-labelledby="stats-bets-h" data-testid="stats-bets">
  <h2 id="stats-bets-h">{t("ui.bets.score_title")}</h2>
  {#if score && score.narrator.of > 0}
    <div class="duel">
      <div><b>{t("ui.bets.narrator")}</b> <span class="n">{score.narrator.hit}/{score.narrator.of}</span><div class="bar"><i style="width:{pct(score.narrator.hit, score.narrator.of)}%"></i></div></div>
      {#if score.you.of > 0}
        <div><b>{t("ui.bets.you")}</b> <span class="n">{score.you.right}/{score.you.of}</span><div class="bar"><i style="width:{pct(score.you.right, score.you.of)}%"></i></div></div>
      {/if}
    </div>
    {#if score.unknown}<p class="hint">{t("ui.bets.unknown_count", { count: score.unknown })}</p>{/if}
  {:else}
    <p class="hint">{t("ui.bets.empty")}</p>
  {/if}

  <h2 id="stats-rate-h" class="second">{t("ui.rating.stats_title")}</h2>
  {#if sum && sum.total > 0}
    <p class="tally" data-testid="stats-rating">
      <span>{t("ui.rating.yes")} <b>{sum.yes}</b></span> · <span>{t("ui.rating.so")} <b>{sum.so}</b></span> · <span>{t("ui.rating.no")} <b>{sum.no}</b></span>
    </p>
    {#if sum.reasons.length}<p class="hint">{sum.reasons.map((x) => `${t(`ui.rating.${x.reason}`)} ${x.n}`).join(" · ")}</p>{/if}
    <p class="hint">{t("ui.rating.stats_total", { count: sum.total, days: sum.days })}</p>
  {:else}
    <p class="hint">{t("ui.rating.stats_empty")}</p>
  {/if}
</section>

<style>
  .bets { margin-top: 24px; }
  h2 { font-size: 15px; font-weight: 600; margin: 0 0 8px; }
  h2.second { margin-top: 18px; }
  .duel { display: grid; gap: 10px; grid-template-columns: repeat(auto-fit, minmax(200px, 1fr)); }
  .n { font-variant-numeric: tabular-nums; color: var(--ink-2); margin-left: 6px; }
  .bar { height: 6px; background: var(--rule); border-radius: 3px; margin-top: 4px; overflow: hidden; }
  .bar i { display: block; height: 100%; background: var(--rail); }
  .tally { margin: 0 0 4px; font-size: 14px; }
  .hint { margin: 4px 0 0; font-size: 12.5px; color: var(--ink-2); }
</style>
