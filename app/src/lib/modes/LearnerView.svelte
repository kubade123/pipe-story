<script lang="ts">
  import { untrack } from "svelte";
  import { learnerAnswer } from "./api";
  import { msg, t, tm, type Msg } from "../i18n.svelte";
  import type { LearnerPage, ReviewCard } from "./types";

  let { page, readonly = false }: { page: LearnerPage; readonly?: boolean; onchanged?: () => void } = $props();

  // the page is re-mounted (keyed) when it is reloaded: a local copy for optimistic updates
  let due: ReviewCard[] = $state(untrack(() => $state.snapshot(page.review?.due ?? []) as ReviewCard[]));
  let answered: ReviewCard[] = $state(untrack(() => $state.snapshot(page.review?.answered ?? []) as ReviewCard[]));
  let open: Record<string, boolean> = $state({});
  let busy: string | null = $state(null);
  let error: Msg | string | null = $state(null);

  const sMax = $derived(Math.max(1, ...page.skills.map((s) => s.learning_min + s.doing_min)));
  const fmt = (sec: number) => { const m = Math.round(sec / 60); return m >= 60 ? `${Math.floor(m / 60)}h ${m % 60}m` : `${m}m`; };

  async function answer(c: ReviewCard, result: "remembered" | "forgot" | "skip") {
    busy = c.card_id;
    error = null;
    try {
      const r = await learnerAnswer(c.card_id, result, page.story_date);
      due = due.filter((x) => x.card_id !== c.card_id);
      answered = [...answered, { ...c, ...r.card, result }];
    } catch (e) {
      error = msg("ui.modes.learner.error", { error: e instanceof Error ? e.message : String(e) });
    } finally {
      busy = null;
    }
  }
</script>

<div class="tiles" data-testid="learner-tiles">
  <div data-testid="learning-tile"><b>{page.learning.learning}</b>{t("ui.modes.learner.learning")}<small>{t("ui.modes.learner.topics", { count: page.topics.length })}</small></div>
  <div><b>{page.learning.doing}</b>{t("ui.modes.learner.doing")}</div>
  <div data-testid="streak-tile"><b>{page.streak.days}</b>{page.streak.days ? t("ui.modes.learner.streak", { count: page.streak.days }) : t("ui.modes.learner.streak_none")}<small>{t("ui.modes.learner.longest", { n: page.streak.longest })}</small></div>
</div>
<div class="ratio" role="img" aria-label={t("ui.modes.learner.ratio", { pct: page.learning.learning_pct })}>
  <i style="width: {page.learning.learning_pct}%"></i><span>{t("ui.modes.learner.ratio", { pct: page.learning.learning_pct })}</span>
</div>

{#if error}<p class="notice err" role="alert">{tm(error)}</p>{/if}

<section class="review" aria-labelledby="review-h" data-testid="learner-review">
  <h2 id="review-h" class="mode-h">{t("ui.modes.learner.review")}</h2>
  <p class="mode-meta">{t("ui.modes.learner.review_dek")}</p>
  {#if !due.length && !answered.length}<p class="empty">{t("ui.modes.learner.no_review")}</p>{/if}
  {#each due as c (c.card_id)}
    <div class="qcard" data-testid="review-card">
      <!-- the heading must not give the answer away: a short label until "Show answer" -->
      <div class="eyebrow" data-testid="review-label">{c.label ?? t("ui.modes.learner.kinds.note")}{" · "}{t("ui.modes.learner.from_day", { date: c.from_date })}</div>
      <p class="q">{c.question}</p>
      {#if open[c.card_id]}<p class="a" data-testid="review-answer">{c.answer}</p><div class="qtopic" data-testid="review-source">{c.topic}</div>{/if}
      <div class="actions">
        <button type="button" class="btn" aria-expanded={!!open[c.card_id]} onclick={() => (open[c.card_id] = !open[c.card_id])}>{open[c.card_id] ? t("ui.modes.learner.hide") : t("ui.modes.learner.show")}</button>
        {#if !readonly}
          <button type="button" class="btn primary" disabled={busy !== null} onclick={() => answer(c, "remembered")} data-testid="review-remembered">{t("ui.modes.learner.remembered")}</button>
          <button type="button" class="btn" disabled={busy !== null} onclick={() => answer(c, "forgot")} data-testid="review-forgot">{t("ui.modes.learner.forgot")}</button>
          <button type="button" class="btn" disabled={busy !== null} onclick={() => answer(c, "skip")} data-testid="review-skip">{t("ui.modes.learner.skip")}</button>
        {/if}
      </div>
    </div>
  {/each}
  {#if answered.length}
    <h3 class="sub">{t("ui.modes.learner.answered")}</h3>
    <ul class="answered" data-testid="review-answered">
      {#each answered as c (c.card_id)}
        <li><b>{c.topic}</b>: {t(`ui.modes.learner.result.${c.result ?? "skip"}`)}{#if c.retired} · {t("ui.modes.learner.learned_for_good")}{:else if c.due} · {t("ui.modes.learner.next_in", { due: c.due })}{/if}</li>
      {/each}
    </ul>
  {/if}
  {#if page.review?.tomorrow?.length}<p class="mode-meta" data-testid="review-tomorrow">{t("ui.modes.learner.tomorrow", { count: page.review.tomorrow.length })}</p>{/if}
</section>

<section aria-labelledby="til-h">
  <h2 id="til-h" class="mode-h">{t("ui.modes.learner.til")}</h2>
  {#if !page.topics.length}
    <p class="empty">{t("ui.modes.learner.none")}</p>
  {:else}
    <div class="tilgrid">
      {#each page.topics as x (x.topic_id)}
        <article class="til" data-testid="til-card" data-kind={x.kind}>
          <div class="eyebrow">{t(`ui.modes.learner.kinds.${x.kind}`)}{#if x.first}{" · "}{x.first}{/if}{#if x.active_sec}{" · "}{fmt(x.active_sec)}{/if}</div>
          <h3>{x.topic}</h3>
          {#if x.til}<p>{x.til}</p>{/if}
          <div class="receipts"><span class="chip src">{x.source}</span>{#each x.skills as k (k)}<span class="chip">{k}</span>{/each}</div>
        </article>
      {/each}
    </div>
  {/if}
  {#if page.sources.length}<p class="mode-meta">{t("ui.modes.learner.sources")}: {page.sources.join(", ")}</p>{/if}
</section>

{#if page.skills.length}
  <section aria-labelledby="skills-h">
    <h2 id="skills-h" class="mode-h">{t("ui.modes.learner.skills")}</h2>
    <ul class="hbars skills" data-testid="skill-map">
      {#each page.skills as s (s.skill)}
        <li aria-label={t("ui.modes.learner.skill_bar", { skill: s.skill, l: s.learning_min, d: s.doing_min, days: s.days })}>
          <span class="hb-label">{s.skill}{#if s.today} •{/if}</span>
          <span class="hb-track" aria-hidden="true"><i style="width: {(s.learning_min / sMax) * 100}%; background: var(--a-5)"></i><i style="width: {(s.doing_min / sMax) * 100}%; background: var(--a-1)"></i></span>
          <span class="hb-val">{s.days}d</span>
        </li>
      {/each}
    </ul>
    <div class="legend"><span><i style="background: var(--a-5)"></i>{t("ui.modes.learner.learning")}</span><span><i style="background: var(--a-1)"></i>{t("ui.modes.learner.doing")}</span></div>
  </section>
{/if}
