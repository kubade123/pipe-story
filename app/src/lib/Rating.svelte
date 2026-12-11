<script lang="ts">
  // End of an episode: one tap, "Kerasa kayak hari gua?" (yes / so-so / no), then optional reasons.
  // Stored locally; a gentle hint of it goes to the next episodes' narrator (pipeline/ratings.py).
  import { onMount } from "svelte";
  import { tl } from "./i18n.svelte";
  import { REASONS, type FeedbackSource, type Rating, type Reason } from "./bets";
  import { desktopFeedback } from "./feedback";

  let { date, storyLang = null, source = desktopFeedback }: { date: string; storyLang?: string | null; source?: FeedbackSource } = $props();
  const S = $derived(tl(storyLang));
  let rating: Rating | null = $state(null);
  let reasons: Reason[] = $state([]);
  let saved = $state(false);
  let pending = $state(0);

  onMount(() => {
    Promise.resolve().then(() => source.read(date)).then((v) => { rating = v.rating?.rating ?? null; reasons = v.rating?.reasons ?? []; pending = v.pending ?? 0; }).catch(() => {});
  });
  async function save() {
    try { pending = (await source.rate(date, rating ?? "none", rating && rating !== "yes" ? reasons : [])).pending ?? 0; saved = true; } catch { saved = false; }
  }
  function tap(r: Rating) {
    rating = rating === r ? null : r;  // tap again to take it back
    if (rating === null || rating === "yes") reasons = [];
    saved = false;
    void save().then(() => (saved = rating !== null));
  }
  function why(r: Reason) {
    reasons = reasons.includes(r) ? reasons.filter((x) => x !== r) : [...reasons, r];
    void save();
  }
</script>

<section class="rate" data-testid="rating" aria-label={S("ui.rating.question")}>
  <h3>{S("ui.rating.question")}</h3>
  <div class="row" role="group" aria-label={S("ui.rating.question")}>
    {#each ["yes", "so", "no"] as const as r (r)}
      <button type="button" class="chip big" class:on={rating === r} aria-pressed={rating === r} data-testid="rate-{r}" onclick={() => tap(r)}>{S(`ui.rating.${r}`)}</button>
    {/each}
  </div>
  {#if rating === "so" || rating === "no"}
    <div class="why" data-testid="rate-reasons">
      <span class="q">{S("ui.rating.why")}</span>
      <div class="row">
        {#each REASONS as r (r)}
          <button type="button" class="chip" class:on={reasons.includes(r)} aria-pressed={reasons.includes(r)} data-testid="reason-{r}" onclick={() => why(r)}>{S(`ui.rating.${r}`)}</button>
        {/each}
      </div>
    </div>
  {/if}
  {#if saved}<p class="thanks" role="status" data-testid="rate-thanks">{S("ui.rating.thanks")}{#if pending}{" · "}{S("ui.bets.waiting")}{/if}</p>{/if}
</section>

<style>
  .rate { margin: 28px 0; padding: 14px 18px; border: 1px solid var(--rule); border-radius: 12px; background: var(--bg-2); }
  h3 { font-size: 15px; margin: 0 0 10px; font-weight: 600; }
  .row { display: flex; flex-wrap: wrap; gap: 8px; }
  .why { margin-top: 12px; display: grid; gap: 6px; }
  .q { font-size: 13px; color: var(--ink-2); }
  .chip { font: inherit; font-size: 13px; padding: 4px 12px; border-radius: 999px; border: 1px solid var(--rule); background: var(--bg, transparent); color: var(--ink); cursor: pointer; }
  .chip.big { font-size: 14.5px; padding: 6px 18px; }
  .chip:hover { border-color: var(--rail); }
  .chip.on { background: var(--rail); border-color: var(--rail); color: var(--bg, #fff); }
  .chip:focus-visible { outline: 2px solid var(--rail); outline-offset: 2px; }
  .thanks { margin: 10px 0 0; font-size: 12.5px; color: var(--ink-2); }
</style>
