<script lang="ts">
  // Weekly boss fight, small card on Home: the boss and its HP (or last week's result).
  import { t } from "./i18n.svelte";
  import { castIcon } from "./icons.svelte";
  import type { IndexBoss } from "./types";

  let { boss }: { boss: IndexBoss } = $props();
  const ic = $derived(castIcon(boss.cast_id));
  const pct = $derived(Math.max(0, Math.min(100, boss.hp)));
</script>

<div class="bosshome" data-testid="boss-home">
  <div class="top">
    {#if ic}<img class="ico" src={ic} alt="" data-icon />{:else}<span class="tile" aria-hidden="true">{boss.name.slice(0, 1)}</span>{/if}
    <span class="k">{t("ui.boss.title")}</span>
    <b>{boss.name}</b>
    <span class="hp">{boss.result ? t(`ui.boss.${boss.result}`) : t("ui.boss.home_hp", { hp: boss.hp })}</span>
  </div>
  <div class="bar" role="progressbar" aria-valuemin="0" aria-valuemax="100" aria-valuenow={boss.hp} aria-label={t("ui.boss.home_hp", { hp: boss.hp })}><i style="width:{pct}%"></i></div>
</div>

<style>
  .bosshome { border: 1px solid var(--rule); border-radius: 10px; padding: 10px 14px; margin: 12px 0 16px; background: var(--bg-2); }
  .top { display: flex; align-items: center; gap: 8px; font-size: 14px; min-width: 0; }
  .k { font-size: 12px; text-transform: uppercase; letter-spacing: .08em; color: var(--ink-3); font-weight: 600; white-space: nowrap; }
  b { font-weight: 600; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .hp { margin-left: auto; color: var(--ink-2); font-variant-numeric: tabular-nums; white-space: nowrap; }
  .ico { width: 18px; height: 18px; border-radius: 4px; flex: none; }
  .tile { width: 18px; height: 18px; border-radius: 4px; display: grid; place-items: center; font: 700 11px/1 var(--sans); color: #fff; background: #c2543f; flex: none; }
  .bar { height: 6px; border-radius: 999px; background: var(--bg-3); overflow: hidden; margin-top: 8px; }
  .bar i { display: block; height: 100%; background: #c2543f; border-radius: 999px; }
</style>
