<script lang="ts">
  import { t } from "../i18n.svelte";
  import { nameIcon } from "../icons.svelte";
  import type { DataPage, Metric } from "./types";

  let { page }: { page: DataPage } = $props();

  const hourly = $derived(page.charts.hourly);
  const hasPhone = $derived(hourly.some((h) => h.phone_min > 0) || page.charts.trend.some((t) => (t.phone_min ?? 0) > 0));
  const hMax = $derived(Math.max(60, ...hourly.map((h) => h.pc_min + h.phone_min)));
  const peak = $derived(hourly.reduce((a, b) => (b.pc_min + b.phone_min > a.pc_min + a.phone_min ? b : a), hourly[0]));
  const trend = $derived(page.charts.trend);
  const tMax = $derived(Math.max(60, ...trend.map((t) => (t.screen_min ?? 0) + (t.phone_min ?? 0))));
  const apps = $derived([...page.charts.apps, ...page.charts.phone_apps]);
  const aMax = $derived(Math.max(1, ...apps.map((a) => a.minutes)));
  const hh = (h: number) => `${String(h).padStart(2, "0")}:00`;
  const fmt = (min: number) => (min >= 60 ? `${Math.floor(min / 60)}h ${min % 60}m` : `${min}m`);

  function badge(m: Metric): string {
    return m.anomaly ? t(`ui.modes.data.${m.anomaly.direction}`) : "";
  }
  function change(m: Metric): string {
    if (m.change_7d_pct != null) return `${m.change_7d_pct > 0 ? "+" : ""}${m.change_7d_pct}%`;
    if (m.change_7d_min != null) return `${m.change_7d_min > 0 ? "+" : ""}${t("ui.modes.data.minutes", { n: m.change_7d_min })}`;
    return "–";
  }
</script>

{#if page.empty}
  <p class="empty">{t("ui.modes.data.empty")}</p>
{:else}
  <blockquote class="commentary" data-testid="data-commentary">{page.commentary}</blockquote>

  <p class="mode-meta">
    {page.anomalies.length ? t("ui.modes.data.anomalies", { count: page.anomalies.length }) : t("ui.modes.data.none_stood_out")} ·
    {page.baseline_days["7d"] >= 3 || page.baseline_days["30d"] >= 3
      ? t("ui.modes.data.baseline", { d7: page.baseline_days["7d"], d30: page.baseline_days["30d"] })
      : t("ui.modes.data.no_baseline")}
  </p>

  <div class="scroll">
    <table class="metrics" data-testid="data-metrics">
      <thead><tr><th scope="col">{t("ui.modes.data.metric")}</th><th scope="col" class="num">{t("ui.modes.data.today")}</th>
        <th scope="col" class="num">{t("ui.modes.data.avg7")}</th><th scope="col" class="num">{t("ui.modes.data.avg30")}</th>
        <th scope="col" class="num">{t("ui.modes.data.change")}</th><th scope="col"><span class="sr-only">{t("ui.modes.data.anomaly")}</span></th></tr></thead>
      <tbody>
        {#each page.metrics as m (m.key)}
          <tr class:anomaly={!!m.anomaly} data-metric={m.key}>
            <th scope="row">{m.label}{#if m.device === "phone"} <span class="dev">{t("ui.modes.data.phone")}</span>{/if}</th>
            <td class="num">{m.today ?? "–"}</td><td class="num">{m.avg_7d ?? "–"}</td><td class="num">{m.avg_30d ?? "–"}</td>
            <td class="num">{change(m)}</td>
            <td>{#if m.anomaly}<span class="flag {m.anomaly.direction}">{badge(m)}</span>{/if}</td>
          </tr>
        {/each}
      </tbody>
    </table>
  </div>

  <section class="chart" aria-labelledby="hourly-h">
    <h2 id="hourly-h" class="mode-h">{t("ui.modes.data.hourly")}</h2>
    <svg viewBox="0 0 480 150" role="img" data-testid="chart-hourly"
      aria-label={t("ui.modes.data.hourly_label", { from: hh(hourly[0]?.hour ?? 4), phone: hasPhone ? t("ui.modes.data.with_phone") : "", peak: peak ? hh(peak.hour) : "–" })}>
      <line x1="0" x2="480" y1="120" y2="120" stroke="var(--rule)" />
      {#each hourly as h, i (i)}
        {@const pc = (h.pc_min / hMax) * 110}
        {@const ph = (h.phone_min / hMax) * 110}
        <rect x={i * 20 + 3} width="14" y={120 - pc} height={pc} rx="2" fill="var(--a-1)"><title>{hh(h.hour)}: {t("ui.modes.data.pc")} {t("ui.modes.data.minutes", { n: h.pc_min })}</title></rect>
        {#if ph > 0}<rect x={i * 20 + 3} width="14" y={120 - pc - ph} height={ph} rx="2" fill="var(--a-6)"><title>{hh(h.hour)}: {t("ui.modes.data.phone")} {t("ui.modes.data.minutes", { n: h.phone_min })}</title></rect>{/if}
        {#if i % 4 === 0}<text x={i === 0 ? 3 : i * 20 + 10} y="140" text-anchor={i === 0 ? "start" : "middle"} class="tick">{hh(h.hour)}</text>{/if}
      {/each}
    </svg>
    <div class="legend"><span><i style="background: var(--a-1)"></i>{t("ui.modes.data.pc")}</span>{#if hasPhone}<span><i style="background: var(--a-6)"></i>{t("ui.modes.data.phone")}</span>{/if}</div>
    <table class="sr-only">
      <caption>{t("ui.modes.data.hourly")}</caption>
      <tbody>{#each hourly as h (h.hour)}<tr><th scope="row">{hh(h.hour)}</th><td>{t("ui.modes.data.pc")} {t("ui.modes.data.minutes", { n: h.pc_min })}</td><td>{t("ui.modes.data.phone")} {t("ui.modes.data.minutes", { n: h.phone_min })}</td></tr>{/each}</tbody>
    </table>
  </section>

  <section class="chart" aria-labelledby="trend-h">
    <h2 id="trend-h" class="mode-h">{t("ui.modes.data.trend")}</h2>
    <svg viewBox="0 0 480 120" role="img" data-testid="chart-trend"
      aria-label={t("ui.modes.data.trend_label", { today: fmt(trend[trend.length - 1]?.screen_min ?? 0) })}>
      <line x1="0" x2="480" y1="100" y2="100" stroke="var(--rule)" />
      {#each trend as tr, i (tr.date)}
        {@const s = ((tr.screen_min ?? 0) / tMax) * 92}
        {@const p = ((tr.phone_min ?? 0) / tMax) * 92}
        {#if tr.screen_min === null}
          <rect x={i * 16 + 2} width="12" y="97" height="3" fill="var(--rule)"><title>{tr.date}: {t("ui.modes.data.no_data")}</title></rect>
        {:else}
          <rect x={i * 16 + 2} width="12" y={100 - s} height={s} rx="2" fill={i === trend.length - 1 ? "var(--rail)" : "var(--a-4)"} opacity={i === trend.length - 1 ? 1 : 0.55}><title>{tr.date}: {fmt(tr.screen_min)}</title></rect>
          {#if p > 0}<rect x={i * 16 + 2} width="12" y={100 - s - p} height={p} rx="2" fill="var(--a-6)" opacity=".8"><title>{tr.date}: {t("ui.modes.data.phone")} {fmt(tr.phone_min ?? 0)}</title></rect>{/if}
        {/if}
      {/each}
      <text x="2" y="116" class="tick">{trend[0]?.date.slice(5)}</text>
      <text x="478" y="116" text-anchor="end" class="tick">{trend[trend.length - 1]?.date.slice(5)}</text>
    </svg>
  </section>

  {#if apps.length}
    <section class="chart" aria-labelledby="apps-h">
      <h2 id="apps-h" class="mode-h">{t("ui.modes.data.apps")}</h2>
      <ul class="hbars" data-testid="chart-apps">
        {#each apps as a (a.device + a.name)}
          {@const ic = nameIcon(a.name)}
          <li>
            <span class="hb-label">{#if ic}<img class="ico inl" src={ic} alt="" data-icon />{/if}{a.name}{#if a.device === "phone"} <span class="dev">{t("ui.modes.data.phone")}</span>{/if}</span>
            <span class="hb-track" aria-hidden="true"><i style="width: {(a.minutes / aMax) * 100}%; background: {a.device === 'phone' ? 'var(--a-6)' : 'var(--a-1)'}"></i></span>
            <span class="hb-val">{fmt(a.minutes)}</span>
          </li>
        {/each}
      </ul>
    </section>
  {/if}
{/if}
