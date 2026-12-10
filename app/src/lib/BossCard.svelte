<script lang="ts">
  // Weekly boss fight, in the episode side panel: the boss, its HP bar, and today's hits
  // and heals with their times. All numbers come from the pipeline (boss.py), never made up here.
  import { t } from "./i18n.svelte";
  import { castIcon } from "./icons.svelte";
  import type { BossState } from "./types";

  let { boss }: { boss: BossState } = $props();
  const ic = $derived(castIcon(boss.boss.cast_id));
  const pct = $derived(Math.max(0, Math.min(100, Math.round((boss.hp / (boss.max_hp || 100)) * 100))));
  const lines = $derived(boss.today?.lines ?? []);
  const text = (l: BossState["today"]["lines"][number]) =>
    l.kind === "hit" ? t("ui.boss.hit", { min: l.minutes, what: l.what, hp: l.hp })
    : l.kind === "heal" ? t("ui.boss.heal", { min: l.minutes, hp: l.hp })
    : t("ui.boss.bonus", { what: t(`ui.boss.bonus_${l.what}`), hp: l.hp });
</script>

<section class="boss" aria-label={t("ui.boss.title")} data-testid="boss-card">
  <div class="eyebrow">{t("ui.boss.title")}</div>
  <div class="who">
    {#if ic}<img class="ico" src={ic} alt="" data-icon />{:else}<span class="tile" aria-hidden="true">{boss.boss.name.slice(0, 1)}</span>{/if}
    <b>{boss.boss.name}</b>
    <span class="hp" data-testid="boss-hp">{t("ui.boss.hp", { hp: boss.hp, max: boss.max_hp })}</span>
  </div>
  <div class="bar" role="progressbar" aria-valuemin="0" aria-valuemax={boss.max_hp} aria-valuenow={boss.hp} aria-label={t("ui.boss.hp", { hp: boss.hp, max: boss.max_hp })}><i style="width:{pct}%"></i></div>
  {#if boss.result}
    <p class="result {boss.result}" data-testid="boss-result"><b>{t(`ui.boss.${boss.result}`)}</b> {t("ui.boss.final", { hp: boss.hp })}</p>
  {/if}
  {#if lines.length}
    <ol data-testid="boss-lines">
      {#each lines as l, i (i)}
        <li class={l.kind}><span class="time">{l.time}</span><span>{text(l)}</span></li>
      {/each}
    </ol>
  {:else}
    <p class="quiet" data-testid="boss-quiet">{t("ui.boss.quiet")}</p>
  {/if}
</section>

<style>
  .boss { margin: 8px 0 28px; padding: 18px 0 6px; border-top: 1px solid var(--rule); }
  .eyebrow { font-size: 12px; text-transform: uppercase; letter-spacing: .08em; color: var(--ink-3); font-weight: 600; margin-bottom: 8px; }
  .who { display: flex; align-items: center; gap: 8px; }
  .who b { font-size: 16px; font-weight: 600; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .ico { width: 22px; height: 22px; border-radius: 5px; flex: none; }
  .tile { width: 22px; height: 22px; border-radius: 5px; display: grid; place-items: center; font: 700 12px/1 var(--sans); color: #fff; background: #c2543f; flex: none; }
  .hp { margin-left: auto; font-size: 13px; color: var(--ink-2); font-variant-numeric: tabular-nums; white-space: nowrap; }
  .bar { height: 10px; border-radius: 999px; background: var(--bg-3); overflow: hidden; margin: 10px 0 12px; }
  .bar i { display: block; height: 100%; background: #c2543f; border-radius: 999px; }
  .result { margin: 0 0 10px; font-size: 14px; color: var(--ink); }
  ol { list-style: none; margin: 0; padding: 0; }
  li { display: grid; grid-template-columns: 3.2em minmax(0, 1fr); gap: 10px; padding: 6px 0; border-bottom: 1px solid var(--rule); font-size: 14px; }
  li:last-child { border-bottom: 0; }
  .time { color: var(--ink-3); font-variant-numeric: tabular-nums; font-size: 13px; }
  li.heal span:last-child { color: var(--ink-2); }
  .quiet { margin: 0; font-size: 14px; color: var(--ink-2); }
</style>
