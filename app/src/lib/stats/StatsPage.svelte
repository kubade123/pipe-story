<script lang="ts">
  // 0.11 Stats: Today / Week / Month screen time (PC + phone) read like a page of the
  // journal: a written paragraph in the storyteller's voice first, then the numbers
  // against the owner's own usual, an annotated chart, the day's chapters, top apps (tap
  // one for its own history), where the time went and the top websites. Everything is
  // computed on this PC by `pipestory stats` (pipeline/pipestory/stats.py); no storyteller call.
  import { onMount, type Snippet } from "svelte";
  import Icon from "../Icon.svelte";
  import BetsStats from "../BetsStats.svelte";
  import { statsApp, statsShow } from "../api";
  import { fmtDate, fmtMinutes, i18n, t, tmsg } from "../i18n.svelte";
  import { monogram } from "../text";
  import { appIcon, siteIcon } from "../icons.svelte";
  import type { AppHistory, Period, StatsApp, StatsPage, StatsSource } from "./types";

  // 0.13: the phone shows the same page from the answers the PC exported (`source`), with its
  // own line under the range bar (`banner`: "as of ..."); an app's history needs the PC's
  // database, so a source without `app` shows the rows without the drill-down.
  let { onepisode, initial = "today", source, banner }: { onepisode?: (date: string) => void; initial?: string; source?: StatsSource; banner?: Snippet<[StatsPage | null]> } = $props();
  const fetchShow = (p: Period, d: string) => (source ? source.show(p, d) : statsShow(p, d));
  const drill = $derived(!source || !!source.app);

  let period: Period = $state("day");
  let date = $state("today");
  let page = $state<StatsPage | null>(null);
  let error = $state("");
  let loading = $state(false);
  let openApp = $state("");
  let history = $state<AppHistory | null>(null);
  let histLoading = $state(false);
  let copied = $state(false);
  let crash: unknown = null; // a drawing error caught by the boundary, for "copy details"
  let seq = 0;

  const PERIODS: Period[] = ["day", "week", "month"];
  const CAT_COLORS: Record<string, string> = {
    code: "--a-1", work: "--a-5", office: "--a-8", chat: "--a-6", social: "--a-3", video: "--a-7", music: "--a-2", reading: "--a-4",
    browser: "--a-2", browsing: "--a-4", games: "--a-7", files: "--a-4", other: "--a-4",
  };
  const KNOWN_CATS = Object.keys(CAT_COLORS);

  async function load() {
    const my = ++seq;
    loading = true;
    error = "";
    try {
      const r = await fetchShow(period, date);
      if (my !== seq) return;
      if ((r as { ok?: boolean }).ok === false) throw new Error((r as { message: string }).message);
      page = r as StatsPage;
      date = page.period.date;
      openApp = "";
      history = null;
    } catch (e) {
      if (my === seq) error = String(e instanceof Error ? e.message : e);
    } finally {
      if (my === seq) loading = false;
    }
  }

  /** What the owner can paste into a bug report: the error, the page asked for, the app. */
  async function copyDetails(message: string) {
    const stack = crash instanceof Error && crash.stack ? crash.stack.split("\n").slice(0, 8).join("\n") : "";
    const text = [`PipeStory Stats: ${message}`, `period=${period} date=${date} lang=${i18n.lang}`, navigator.userAgent, stack].filter(Boolean).join("\n");
    try {
      await navigator.clipboard.writeText(text);
      copied = true;
      setTimeout(() => (copied = false), 2000);
    } catch {
      copied = false;
    }
  }

  function setPeriod(p: Period) {
    if (p === period) return;
    period = p;
    load();
  }
  function go(d: string | null) {
    if (!d) return;
    date = d;
    load();
  }
  function pick(e: Event) {
    const v = (e.currentTarget as HTMLInputElement).value;
    if (v) go(v);
  }

  async function toggleApp(a: StatsApp) {
    if (!drill) return;
    if (openApp === a.name) {
      openApp = "";
      return;
    }
    openApp = a.name;
    history = null;
    histLoading = true;
    try {
      const r = await (source?.app ?? statsApp)(a.name, page?.period.to && page.period.to < page.period.today ? page.period.to : (page?.period.today ?? date));
      if (openApp === a.name && (r as { ok?: boolean }).ok !== false) history = r as AppHistory;
    } catch {
      history = null;
    } finally {
      histLoading = false;
    }
  }

  onMount(() => {
    date = initial;
    load();
  });

  const m = (sec: number) => fmtMinutes(sec / 60);
  const pctOf = (x: number, total: number) => (total ? Math.round((100 * x) / total) : 0);
  const catLabel = (k: string) => (KNOWN_CATS.includes(k) ? t(`ui.stats.cat.${k}`) : k);
  const catColor = (k: string) => `var(${CAT_COLORS[k] ?? "--a-4"})`;
  const hh = (h: number) => String(h).padStart(2, "0");

  const label = $derived.by(() => {
    if (!page) return "";
    const p = page.period;
    if (p.kind === "day") return fmtDate(p.date, { weekday: "long", day: "numeric", month: "long" });
    if (p.kind === "month") return fmtDate(p.from, { month: "long", year: "numeric" });
    return t("ui.stats.range", { from: fmtDate(p.from, { day: "numeric", month: "short" }), to: fmtDate(p.to, { day: "numeric", month: "short" }) });
  });
  const isToday = $derived(!!page && page.period.from <= page.period.today && page.period.today <= page.period.to);
  const h = $derived(page?.headline);
  const s = $derived(page?.summary);
  const empty = $derived(!!page && !page.summary.screen_sec);
  const bars = $derived(page?.bars ?? []);
  const barMax = $derived(Math.max(1, ...bars.map((b) => b.pc_sec + b.phone_sec)));
  const hasPhone = $derived(bars.some((b) => b.phone_sec > 0));
  const appMax = $derived(Math.max(1, ...(s?.apps ?? []).map((a) => a.sec)));
  const siteMax = $derived(Math.max(1, ...(s?.sites ?? []).map((x) => x.sec)));
  // donut: the biggest six named categories; "other" (unknown apps) and the rest together
  // in ONE "other" slice. 0.15.1: a second "other" was a duplicate key and the page never drew.
  const donut = $derived.by(() => {
    const cats = s?.categories ?? [];
    const top = cats.filter((c) => c.key !== "other").slice(0, 6);
    const rest = Math.max(0, (s?.screen_sec ?? 0) - top.reduce((a, c) => a + c.sec, 0));
    const restPct = pctOf(rest, s?.screen_sec ?? 0);
    const all = (restPct >= 1 ? [...top, { key: "other", sec: rest, pct: restPct }] : top).filter((c) => c.pct >= 1);
    const total = all.reduce((a, c) => a + c.sec, 0) || 1;
    let at = 0;
    return all.map((c) => {
      const len = (c.sec / total) * 100;
      const seg = { ...c, dash: `${Math.max(0, len - 0.6)} ${100 - Math.max(0, len - 0.6)}`, offset: 25 - at };
      at += len;
      return seg;
    });
  });
  const tick = (b: { hour?: number; date?: string }, i: number) => {
    if (page?.bars_kind === "hour") return i % 3 === 0 ? hh(b.hour ?? 0) : "";
    if (page?.period.kind === "week") return fmtDate(b.date ?? "", { weekday: "short" });
    const day = Number((b.date ?? "").slice(8));
    return day === 1 || day % 5 === 0 ? String(day) : "";
  };
  const barTitle = (b: { hour?: number; date?: string; pc_sec: number; phone_sec: number }) =>
    `${page?.bars_kind === "hour" ? `${hh(b.hour ?? 0)}:00` : fmtDate(b.date ?? "", { weekday: "short", day: "numeric", month: "short" })} · ${t("ui.stats.pc")} ${m(b.pc_sec)}${b.phone_sec ? ` · ${t("ui.stats.phone")} ${m(b.phone_sec)}` : ""}`;
  const callout = $derived(page?.story.callouts[0] ?? null);
  const calloutLeft = $derived(callout && bars.length ? Math.min(86, Math.max(14, ((callout.at + 0.5) / bars.length) * 100)) : 50);
  const histMax = $derived(Math.max(1, ...(history?.weeks ?? []).map((w) => w.sec)));
  const hourMax = $derived(Math.max(1, ...(history?.hours ?? [])));
  const delta = (pct: number | null | undefined) =>
    pct == null ? "" : pct >= 10 ? t("ui.stats.up", { pct }) : pct <= -10 ? t("ui.stats.down", { pct: -pct }) : t("ui.stats.same");
  const lang = $derived(i18n.lang);
</script>

<section class="st-root page gutter" aria-labelledby="stats-h" data-testid="stats-page" data-lang={lang}>
  <header class="st-head">
    <p class="kicker">{t("ui.stats.kicker")}</p>
    <h1 id="stats-h" class="page-title">{t("ui.stats.title")}</h1>
    <p class="lede">{t("ui.stats.dek")}</p>
  </header>

  <div class="rangebar" role="group" aria-label={t("ui.stats.range_label")}>
    <div class="seg" role="tablist" aria-label={t("ui.stats.period_label")}>
      {#each PERIODS as p (p)}
        <button type="button" role="tab" aria-selected={period === p} data-period={p} onclick={() => setPeriod(p)}>{t(`ui.stats.period.${p}`)}</button>
      {/each}
    </div>
    <div class="st-nav">
      <button type="button" class="iconbtn" data-action="stats-prev" aria-label={t("ui.stats.prev")} disabled={!page?.period.prev || loading} onclick={() => go(page?.period.prev ?? null)}>
        <span class="flip"><Icon name="chev" size="sm" /></span></button>
      <span class="st-when" data-testid="stats-when">{label}</span>
      <button type="button" class="iconbtn" data-action="stats-next" aria-label={t("ui.stats.next")} disabled={!page?.period.next || loading} onclick={() => go(page?.period.next ?? null)}>
        <Icon name="chev" size="sm" /></button>
      <label class="picker"><span class="sr-only">{t("ui.stats.pick_date")}</span>
        <input type="date" data-testid="stats-date" value={page?.period.date ?? ""} max={page?.period.today ?? undefined} onchange={pick} /></label>
      {#if page && !isToday}<button type="button" class="chip quiet" onclick={() => go("today")}>{t("ui.stats.back_today")}</button>{/if}
    </div>
  </div>

  {@render banner?.(page)}

  {#snippet problem(message: string, retry: () => void)}
    <div class="notice err st-problem" role="alert" data-testid="stats-error">
      <p>{t("ui.stats.failed", { error: tmsg(message) })}</p>
      <p class="st-actions">
        <button type="button" class="chip" data-action="stats-retry" onclick={retry}>{t("ui.stats.retry")}</button>
        <button type="button" class="chip quiet" data-action="stats-copy" onclick={() => copyDetails(message)}>{copied ? t("ui.stats.copied") : t("ui.stats.copy_details")}</button>
      </p>
    </div>
  {/snippet}

  <svelte:boundary onerror={(e) => (crash = e)}>
  {#if error}
    {@render problem(error, load)}
  {:else if !page}
    <!-- 0.15.1: a skeleton shaped like the page (story, number cards, chart, apps) -->
    <div class="st-skel" data-testid="stats-skeleton" aria-busy="true">
      <p class="sr-only" aria-live="polite">{t("ui.stats.loading")}</p>
      <div class="sk-words" aria-hidden="true"><i class="sk" style="width: 96%"></i><i class="sk" style="width: 88%"></i><i class="sk" style="width: 92%"></i><i class="sk" style="width: 54%"></i></div>
      <div class="sk-tiles" aria-hidden="true"><i class="sk big"></i><i class="sk"></i><i class="sk"></i><i class="sk"></i></div>
      <div class="sk-chart" aria-hidden="true">{#each [28, 44, 62, 38, 80, 70, 52, 90, 66, 40, 58, 34] as h, i (i)}<i class="sk" style="height: {h}%"></i>{/each}</div>
      <div class="sk-apps" aria-hidden="true">{#each [86, 64, 48, 32, 20] as w, i (i)}<div><i class="sk dot"></i><i class="sk" style="width: {w}%"></i></div>{/each}</div>
    </div>
  {:else}
    <div class="st-body" class:dim={loading} aria-busy={loading}>
      {#if page.busy}<p class="hint note">{t("ui.stats.busy")}</p>{/if}

      <article class="words" data-testid="stats-story">
        <h2 class="sr-only">{t("ui.stats.in_words")}</h2>
        <p>{page.story.paragraph.join(" ")}</p>
        {#if page.episode && onepisode}
          <button type="button" class="linkish ep" data-testid="stats-episode" onclick={() => onepisode?.(page!.episode!.date)}>
            {page.episode.title ? t("ui.stats.read_episode", { n: page.episode.episode_no ?? "", title: page.episode.title }) : t("ui.stats.read_episode_plain")}</button>
        {/if}
        {#if page.live_days.length && isToday}<p class="hint">{t("ui.stats.live")}</p>{/if}
      </article>

      {#if empty}
        <div class="st-empty" data-testid="stats-empty">
          <p>{t(`ui.stats.empty.${page.period.kind}`)}</p>
          <p class="hint">{t("ui.stats.empty_hint")}</p>
        </div>
      {:else if h && s}
        <dl class="st-tiles" data-testid="stats-tiles">
          <div class="st-tile big">
            <dt>{t(page.period.kind === "day" ? "ui.stats.screen_time" : "ui.stats.screen_time_total")}</dt>
            <dd><b>{m(h.screen_sec)}</b>
              {#if page.period.kind !== "day"}<small>{t("ui.stats.per_day", { time: m(h.avg_day_sec) })}</small>{/if}
              {#if h.screen_delta_pct != null}
                <span class="delta" class:up={h.screen_delta_pct >= 10} class:down={h.screen_delta_pct <= -10} data-testid="stats-delta">{delta(h.screen_delta_pct)}</span>
                <small>{t("ui.stats.usual_is", { time: m(page.baseline.screen_sec ?? 0) })}</small>
              {:else}
                <small>{t("ui.stats.no_usual", { count: page.baseline.needs })}</small>
              {/if}
            </dd>
            <div class="split" aria-hidden="true"><i style="width: {pctOf(h.pc_sec, h.screen_sec)}%; background: var(--a-1)"></i><i style="width: {pctOf(h.phone_sec, h.screen_sec)}%; background: var(--a-6)"></i></div>
            <small class="leg"><span><i style="background: var(--a-1)"></i>{t("ui.stats.pc")} {m(h.pc_sec)}</span>{#if h.phone_sec}<span><i style="background: var(--a-6)"></i>{t("ui.stats.phone")} {m(h.phone_sec)}</span>{/if}</small>
          </div>
          <div class="st-tile">
            <dt>{t("ui.stats.sessions")}</dt>
            <dd><b>{page.period.kind === "day" ? h.sessions : h.sessions_day}</b>
              {#if page.period.kind !== "day"}<small>{t("ui.stats.sessions_per_day")}</small>{/if}
              {#if h.sessions_delta_pct != null}<span class="delta" class:up={h.sessions_delta_pct >= 10} class:down={h.sessions_delta_pct <= -10}>{delta(h.sessions_delta_pct)}</span>{/if}
            </dd>
          </div>
          <div class="st-tile">
            <dt>{t("ui.stats.devices")}</dt>
            <dd><b>{h.devices.pc + h.devices.phone}</b><small>{[h.devices.pc ? t("ui.stats.devices_pc", { count: h.devices.pc }) : "", h.devices.phone ? t("ui.stats.devices_phone", { count: h.devices.phone }) : ""].filter(Boolean).join(" · ")}</small></dd>
          </div>
          <div class="st-tile">
            <dt>{t(page.period.kind === "day" ? "ui.stats.first_last" : "ui.stats.first_last_usual")}</dt>
            <dd><b class="clock">{h.first_local ?? "–"}<span class="sep">–</span>{h.last_local ?? "–"}</b></dd>
          </div>
          <div class="st-tile">
            <dt>{t("ui.stats.focus_scroll")}</dt>
            <dd><b>{s.focus_pct}%<span class="sep">/</span>{s.scroll_pct}%</b><small>{t("ui.stats.focus_scroll_hint", { focus: m(s.focus_sec), scroll: m(s.scroll_sec) })}</small></dd>
          </div>
          {#if page.streak >= 2}
            <div class="st-tile">
              <dt>{t("ui.stats.streak")}</dt>
              <dd><b>{page.streak}</b><small>{t("ui.stats.streak_hint")}</small></dd>
            </div>
          {/if}
        </dl>

        <section class="block chart" aria-labelledby="stats-chart-h">
          <h2 id="stats-chart-h" class="sh">{t(page.bars_kind === "hour" ? "ui.stats.hourly" : "ui.stats.daily")}</h2>
          <div class="plot">
            {#if callout}<p class="callout" style="left: {calloutLeft}%" data-testid="stats-callout">{callout.text}</p>{/if}
            <div class="bars" class:many={bars.length > 24} role="img" data-testid="stats-chart"
              aria-label={t("ui.stats.chart_label", { total: m(h.screen_sec), peak: callout?.text ?? "" })}>
              {#each bars as b, i (i)}
                {@const pc = (b.pc_sec / barMax) * 100}
                {@const ph = (b.phone_sec / barMax) * 100}
                <div class="st-col" class:hot={callout?.at === i} title={barTitle(b)}>
                  <div class="stack"><i class="ph" style="height: {ph}%"></i><i class="pc" style="height: {pc}%"></i></div>
                  <span class="tick">{tick(b, i)}</span>
                </div>
              {/each}
            </div>
          </div>
          <div class="st-legend"><span><i style="background: var(--a-1)"></i>{t("ui.stats.pc")}</span>{#if hasPhone}<span><i style="background: var(--a-6)"></i>{t("ui.stats.phone")}</span>{/if}</div>
          <table class="sr-only">
            <caption>{t(page.bars_kind === "hour" ? "ui.stats.hourly" : "ui.stats.daily")}</caption>
            <tbody>{#each bars as b, i (i)}<tr><td>{barTitle(b)}</td></tr>{/each}</tbody>
          </table>
        </section>

        {#if page.chapters.length}
          <section class="block" aria-labelledby="stats-ch-h">
            <h2 id="stats-ch-h" class="sh">{t("ui.stats.chapters")}</h2>
            <ol class="chapters" data-testid="stats-chapters">
              {#each page.chapters as c (c.key)}
                <li class:st-quiet={!c.sec}>
                  <span class="ck">{t(`ui.stats.chapter.${c.key}`)} <small>{c.from}–{c.to}</small></span>
                  <p>{page.story.chapters[c.key] ?? ""}</p>
                  {#if c.sec}<span class="cbar" aria-hidden="true"><i style="width: {pctOf(c.sec, h.screen_sec)}%"></i></span>{/if}
                </li>
              {/each}
            </ol>
          </section>
        {/if}

        <div class="twocol">
          <section class="block" aria-labelledby="stats-apps-h">
            <h2 id="stats-apps-h" class="sh">{t("ui.stats.apps")}</h2>
            <ul class="apps" data-testid="stats-apps">
              {#each s.apps.slice(0, 12) as a, i (`${i}:${a.name}`)}
                {@const ic = appIcon(a.keys)}
                <li class:open={openApp === a.name}>
                  <button type="button" class="arow" class:flat={!drill} aria-expanded={drill ? openApp === a.name : undefined} tabindex={drill ? undefined : -1} data-app={a.name} onclick={() => toggleApp(a)}>
                    {#if ic}<img class="mono ico" src={ic} alt="" data-icon />{:else}<span class="mono" style="background: {catColor(a.category)}" aria-hidden="true">{monogram(a.name)}</span>{/if}
                    <span class="st-nm">{a.name} <span class="dev {a.device}">{t(`ui.stats.dev.${a.device}`)}</span></span>
                    <span class="tm">{m(a.sec)} <small>{a.pct}%</small></span>
                    <span class="track" aria-hidden="true"><i style="width: {(a.sec / appMax) * 100}%; background: {catColor(a.category)}"></i></span>
                    <small class="ss">{t("ui.stats.sessions_n", { count: a.sessions })} · {catLabel(a.category)}</small>
                  </button>
                  {#if openApp === a.name}
                    <div class="hist" data-testid="stats-app-history">
                      {#if histLoading}<p class="hint">{t("ui.stats.loading")}</p>
                      {:else if history}
                        {#if history.line}<p class="hline">{#if ic}<img class="hico" src={ic} alt="" data-icon />{/if}{history.line}</p>{/if}
                        <p class="hint">{t("ui.stats.weeks", { count: history.weeks.length })}</p>
                        <div class="wk" role="img" aria-label={t("ui.stats.weeks_label", { name: history.name, total: m(history.total_sec) })}>
                          {#each history.weeks as w (w.from)}<span title="{fmtDate(w.from, { day: 'numeric', month: 'short' })}: {m(w.sec)}"><i style="height: {(w.sec / histMax) * 100}%"></i></span>{/each}
                        </div>
                        <p class="hint">{t("ui.stats.hours_of_day")}</p>
                        <div class="hrs" aria-hidden="true">
                          {#each history.hours as v, hr (hr)}<i style="opacity: {0.08 + 0.92 * (v / hourMax)}" title="{hh(hr)}:00"></i>{/each}
                        </div>
                        <div class="hrs-t" aria-hidden="true"><span>00</span><span>06</span><span>12</span><span>18</span><span>24</span></div>
                      {/if}
                    </div>
                  {/if}
                </li>
              {/each}
            </ul>
          </section>

          <div class="st-side">
            {#if donut.length}
              <section class="block" aria-labelledby="stats-cat-h">
                <h2 id="stats-cat-h" class="sh">{t("ui.stats.categories")}</h2>
                <div class="donut" data-testid="stats-categories">
                  <svg viewBox="0 0 42 42" role="img" aria-label={donut.map((c) => `${catLabel(c.key)} ${c.pct}%`).join(", ")}>
                    <circle cx="21" cy="21" r="15.915" fill="none" stroke="var(--bg-3)" stroke-width="6" />
                    {#each donut as c (c.key)}
                      <circle cx="21" cy="21" r="15.915" fill="none" stroke={catColor(c.key)} stroke-width="6" stroke-dasharray={c.dash} stroke-dashoffset={c.offset} />
                    {/each}
                    <text x="21" y="22.6" text-anchor="middle" class="dc">{m(s.screen_sec)}</text>
                  </svg>
                  <ul>
                    {#each donut as c (c.key)}<li><i style="background: {catColor(c.key)}"></i><span>{catLabel(c.key)}</span><b>{c.pct}%</b></li>{/each}
                  </ul>
                </div>
              </section>
            {/if}
            <section class="block" aria-labelledby="stats-sites-h">
              <h2 id="stats-sites-h" class="sh">{t("ui.stats.sites")}</h2>
              {#if s.sites.length}
                <ul class="sites" data-testid="stats-sites">
                  {#each s.sites.slice(0, 8) as x, i (`${i}:${x.domain}`)}
                    {@const ic = siteIcon(x.domain)}
                    <li>{#if ic}<img class="mono st-sm ico" src={ic} alt="" data-icon />{:else}<span class="mono st-sm" style="background: {catColor(x.category)}" aria-hidden="true">{monogram(x.domain)}</span>{/if}
                      <span class="st-nm">{x.domain}</span><span class="tm">{m(x.sec)}</span>
                      <span class="track" aria-hidden="true"><i style="width: {(x.sec / siteMax) * 100}%; background: {catColor(x.category)}"></i></span></li>
                  {/each}
                </ul>
              {:else}
                <p class="hint">{t("ui.stats.no_sites")}</p>
              {/if}
            </section>
          </div>
        </div>
      {/if}

      {#if !source}<BetsStats />{/if}

      <p class="st-foot hint">{t("ui.stats.privacy")}</p>
    </div>
  {/if}
    {#snippet failed(e, reset)}
      {@render problem(String(e instanceof Error ? e.message : e), () => { page = null; crash = null; reset(); load(); })}
    {/snippet}
  </svelte:boundary>
</section>

<style>
  .st-root { max-width: 980px; margin-inline: auto; }
  .kicker { font-family: var(--mono); font-size: 11px; letter-spacing: .08em; text-transform: uppercase; color: var(--rail); margin: 0; }
  .rangebar { display: flex; flex-wrap: wrap; gap: 10px 16px; align-items: center; justify-content: space-between; border-block: 1px solid var(--rule); padding-block: 10px; margin-bottom: 22px; }
  .seg { display: inline-flex; background: var(--bg-3); border-radius: 999px; padding: 3px; }
  .seg button { border: 0; background: none; font: inherit; font-size: 13.5px; padding: 5px 14px; border-radius: 999px; color: var(--ink-2); cursor: pointer; }
  .seg button[aria-selected="true"] { background: var(--paper); color: var(--ink); font-weight: 600; box-shadow: 0 1px 2px rgba(0, 0, 0, .12); }
  .st-nav { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; min-width: 0; }
  .flip { display: inline-flex; transform: scaleX(-1); }
  .st-when { font-weight: 600; font-size: 14.5px; min-width: 0; }
  .picker input { font: inherit; font-size: 13px; color: var(--ink); background: var(--paper); border: 1px solid var(--rule-2); border-radius: 8px; padding: 4px 8px; color-scheme: light dark; }
  .st-skel { display: grid; gap: 22px; }
  .sk { display: block; background: linear-gradient(90deg, var(--bg-3) 0%, var(--bg-2) 50%, var(--bg-3) 100%); background-size: 200% 100%; border-radius: 6px; animation: sk-shimmer 1.4s ease-in-out infinite; }
  .sk-words { display: grid; gap: 10px; border-left: 3px solid var(--rule-2); padding: 4px 0 4px 18px; max-width: 720px; }
  .sk-words .sk { height: 16px; }
  .sk-tiles { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 150px), 1fr)); gap: 10px; }
  .sk-tiles .sk { height: 78px; border-radius: 10px; }
  .sk-tiles .sk.big { grid-column: span 2; }
  .sk-chart { display: flex; align-items: flex-end; gap: 6px; height: 140px; border-bottom: 1px solid var(--rule); }
  .sk-chart .sk { flex: 1; border-radius: 4px 4px 0 0; }
  .sk-apps { display: grid; gap: 12px; }
  .sk-apps div { display: grid; grid-template-columns: 32px minmax(0, 1fr); gap: 12px; align-items: center; }
  .sk-apps .sk { height: 14px; }
  .sk-apps .sk.dot { width: 32px; height: 32px; border-radius: 8px; }
  @keyframes sk-shimmer { from { background-position: 100% 0; } to { background-position: -100% 0; } }
  @media (prefers-reduced-motion: reduce) { .sk { animation: none; background: var(--bg-3); } }
  @media (max-width: 520px) { .sk-tiles .sk.big { grid-column: auto; } }
  .st-problem p { margin: 0 0 8px; }
  .st-actions { display: flex; flex-wrap: wrap; gap: 8px; margin: 0; }
  .st-body.dim { opacity: .55; transition: opacity .15s; }
  .words { font-family: var(--serif); font-size: clamp(17px, 2.1vw, 19.5px); line-height: 1.62; border-left: 3px solid var(--rail); padding: 4px 0 4px 18px; margin: 0 0 26px; max-width: 720px; }
  .words p { margin: 0 0 8px; }
  .words .ep { font-family: var(--sans); font-size: 14px; }
  .note { margin-bottom: 12px; }
  .st-empty { border: 1px dashed var(--rule-2); border-radius: 10px; padding: 22px; text-align: center; color: var(--ink-2); }
  .st-tiles { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 150px), 1fr)); gap: 10px; margin: 0 0 8px; }
  .st-tile { border: 1px solid var(--rule); border-radius: 10px; padding: 12px 14px; display: grid; gap: 4px; align-content: start; min-width: 0; }
  .st-tile.big { grid-column: span 2; }
  .st-tile dt { font-family: var(--mono); font-size: 10.5px; letter-spacing: .06em; text-transform: uppercase; color: var(--ink-2); }
  .st-tile dd { margin: 0; display: flex; flex-wrap: wrap; align-items: baseline; gap: 4px 10px; }
  .st-tile b { font-size: 24px; font-weight: 700; letter-spacing: -.02em; font-variant-numeric: tabular-nums; }
  .st-tile.big b { font-size: 34px; }
  .st-tile b.clock { font-size: 20px; }
  .st-tile small { font-size: 12.5px; color: var(--ink-2); }
  .sep { color: var(--ink-3); margin-inline: 4px; font-weight: 400; }
  .delta { font-size: 12.5px; font-weight: 600; border-radius: 999px; padding: 1px 9px; background: var(--bg-3); color: var(--ink-2); }
  .delta.up { color: var(--a-3); background: color-mix(in srgb, var(--a-3) 12%, transparent); }
  .delta.down { color: var(--a-5); background: color-mix(in srgb, var(--a-5) 14%, transparent); }
  .split { display: flex; height: 6px; border-radius: 999px; overflow: hidden; background: var(--bg-3); margin-top: 4px; }
  .leg, .st-legend { display: flex; flex-wrap: wrap; gap: 4px 14px; font-size: 12.5px; color: var(--ink-2); }
  .leg i, .st-legend i { display: inline-block; width: 9px; height: 9px; border-radius: 2px; margin-right: 6px; }
  .block { margin-top: 30px; min-width: 0; }
  .sh { font-size: 17px; font-weight: 700; letter-spacing: -.01em; margin: 0 0 12px; }
  .plot { position: relative; padding-top: 34px; }
  .callout { position: absolute; top: 0; transform: translateX(-50%); margin: 0; font-size: 12.5px; font-weight: 600; background: var(--ink); color: var(--paper);
    border-radius: 6px; padding: 3px 9px; white-space: nowrap; max-width: 92%; overflow: hidden; text-overflow: ellipsis; }
  .bars { display: flex; align-items: stretch; gap: 3px; height: 180px; border-bottom: 1px solid var(--rule-2); }
  .bars.many { gap: 2px; }
  .st-col { flex: 1; display: flex; flex-direction: column; justify-content: flex-end; position: relative; min-width: 0; }
  .stack { display: flex; flex-direction: column; justify-content: flex-end; height: 100%; }
  .stack i { display: block; width: 100%; border-radius: 2px; min-height: 0; }
  .stack .pc { background: var(--a-1); }
  .stack .ph { background: var(--a-6); }
  .st-col.hot .stack i { outline: 2px solid var(--ink); outline-offset: 1px; }
  .tick { position: absolute; top: calc(100% + 4px); left: 50%; transform: translateX(-50%); font-family: var(--mono); font-size: 10.5px; color: var(--ink-2); white-space: nowrap; }
  .st-legend { margin-top: 24px; }
  .chapters { list-style: none; padding: 0; margin: 0; display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 220px), 1fr)); gap: 10px; }
  .chapters li { border: 1px solid var(--rule); border-radius: 10px; padding: 12px 14px; display: grid; gap: 6px; align-content: start; }
  .chapters li.st-quiet { opacity: .7; }
  .chapters p { margin: 0; font-family: var(--serif); font-size: 15.5px; line-height: 1.5; }
  .ck { font-weight: 700; font-size: 14px; }
  .ck small { font-family: var(--mono); font-weight: 400; color: var(--ink-2); font-size: 11px; margin-left: 4px; }
  .cbar { height: 4px; background: var(--bg-3); border-radius: 999px; overflow: hidden; display: block; }
  .cbar i { display: block; height: 100%; background: var(--rail); }
  .twocol { display: grid; grid-template-columns: minmax(0, 1.35fr) minmax(0, 1fr); gap: 0 34px; }
  .apps, .sites { list-style: none; padding: 0; margin: 0; display: grid; gap: 2px; }
  .arow { width: 100%; display: grid; grid-template-columns: 34px minmax(0, 1fr) auto; grid-template-areas: "m n t" "m b b" "m s s"; gap: 3px 10px; align-items: center;
    text-align: left; background: none; border: 0; border-radius: 8px; padding: 8px 6px; cursor: pointer; font: inherit; color: inherit; }
  .arow.flat { cursor: default; }
  .arow:hover:not(.flat), .open .arow { background: var(--bg-2); }
  .mono { grid-area: m; width: 32px; height: 32px; border-radius: 8px; color: #fff; display: grid; place-items: center; font-size: 12px; font-weight: 700; letter-spacing: .02em; }
  .mono.st-sm { width: 24px; height: 24px; font-size: 10px; border-radius: 6px; }
  .hico { width: 18px; height: 18px; vertical-align: -4px; margin-right: 6px; object-fit: contain; }
  .mono.ico { object-fit: contain; background: none; border-radius: 6px; }
  .st-nm { grid-area: n; font-weight: 600; font-size: 14.5px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; min-width: 0; }
  .tm { grid-area: t; font-variant-numeric: tabular-nums; font-size: 14px; white-space: nowrap; }
  .tm small { color: var(--ink-2); margin-left: 4px; }
  .track { grid-area: b; height: 5px; background: var(--bg-3); border-radius: 999px; overflow: hidden; display: block; }
  .track i { display: block; height: 100%; border-radius: 999px; }
  .ss { grid-area: s; font-size: 12px; color: var(--ink-2); }
  .dev { font-size: 10.5px; font-weight: 600; border-radius: 999px; padding: 0 7px; margin-left: 4px; border: 1px solid var(--rule-2); color: var(--ink-2); vertical-align: 1px; }
  .dev.phone { color: var(--a-6); border-color: color-mix(in srgb, var(--a-6) 45%, transparent); }
  .dev.both { color: var(--rail); border-color: color-mix(in srgb, var(--rail) 45%, transparent); }
  .hist { margin: 2px 6px 12px 50px; padding: 10px 12px; border-left: 2px solid var(--rule-2); }
  .hline { font-family: var(--serif); margin: 0 0 8px; line-height: 1.5; }
  .wk { display: flex; align-items: flex-end; gap: 4px; height: 56px; margin: 4px 0 10px; }
  .wk span { flex: 1; height: 100%; display: flex; align-items: flex-end; background: var(--bg-2); border-radius: 3px; }
  .wk i { display: block; width: 100%; background: var(--rail); border-radius: 3px; }
  .hrs { display: grid; grid-template-columns: repeat(24, 1fr); gap: 2px; height: 14px; }
  .hrs i { background: var(--rail); border-radius: 2px; }
  .hrs-t { display: flex; justify-content: space-between; font-family: var(--mono); font-size: 10px; color: var(--ink-2); margin-top: 3px; }
  .sites li { display: grid; grid-template-columns: 24px minmax(0, 1fr) auto; grid-template-areas: "m n t" "m b b"; gap: 3px 10px; align-items: center; padding: 6px; }
  .sites .mono { grid-area: m; }
  .sites .st-nm { font-weight: 500; font-size: 13.5px; }
  .donut { display: grid; grid-template-columns: 140px minmax(0, 1fr); gap: 16px; align-items: center; }
  .donut svg { width: 140px; height: 140px; transform: rotate(0deg); }
  .donut .dc { font-size: 4.6px; font-weight: 700; fill: var(--ink); font-family: var(--sans); }
  .donut ul { list-style: none; margin: 0; padding: 0; display: grid; gap: 6px; font-size: 13px; }
  .donut li { display: grid; grid-template-columns: 10px minmax(0, 1fr) auto; gap: 8px; align-items: center; }
  .donut li i { width: 10px; height: 10px; border-radius: 3px; }
  .donut li span { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .donut li b { font-variant-numeric: tabular-nums; font-weight: 600; }
  .st-foot { margin-top: 36px; border-top: 1px solid var(--rule); padding-top: 14px; }
  @media (max-width: 860px) { .twocol { grid-template-columns: minmax(0, 1fr); } }
  @media (max-width: 560px) {
    .st-tile.big { grid-column: 1 / -1; }
    .bars { height: 150px; gap: 1px; }
    .tick { font-size: 9.5px; }
    .donut { grid-template-columns: 110px minmax(0, 1fr); }
    .donut svg { width: 110px; height: 110px; }
    .hist { margin-left: 8px; }
    .plot { padding-top: 0; }
    .callout { position: static; transform: none; display: inline-block; margin-bottom: 8px; white-space: normal; max-width: 100%; }
  }
</style>
