<script lang="ts">
  // Looking back (M6, PRD §3.3): the proud-moments shelf, week and month
  // summaries, the season finale of each year, and export (PDF book,
  // Markdown or JSON archive).
  import { onMount } from "svelte";
  import { exportRange, periodsList, shelfList, summaryFor, type Periods, type ShelfItem, type Summary } from "./api";
  import { fmtDate, t } from "./i18n.svelte";
  import { shortDate } from "./text";

  let { onopen, newest = null, oldest = null }: { onopen?: (date: string) => void; newest?: string | null; oldest?: string | null } = $props();

  let periods: Periods | null = $state(null);
  let shelf: ShelfItem[] = $state([]);
  let summary: Summary | null = $state(null);
  let busy = $state("");
  let error = $state("");
  let from = $state("");
  let to = $state("");
  let format: "pdf" | "md" | "json" = $state("pdf");
  let exported: { path: string; episodes?: number; pages?: number } | null = $state(null);

  async function load() {
    try {
      [periods, shelf] = await Promise.all([periodsList(), shelfList()]);
      error = "";
    } catch (e) {
      error = String(e);
    }
  }

  async function show(kind: "week" | "month" | "year", key: string) {
    busy = `${kind}:${key}`;
    error = "";
    try {
      summary = await summaryFor(kind, key);
    } catch (e) {
      error = String(e);
    } finally {
      busy = "";
    }
  }

  async function doExport() {
    busy = "export";
    exported = null;
    error = "";
    try {
      const r = await exportRange(from, to, format);
      if (!r.ok || !r.path) throw new Error(r.message || t("ui.lookback.export_failed"));
      exported = { path: r.path, episodes: r.episodes, pages: r.pages };
    } catch (e) {
      error = String(e);
    } finally {
      busy = "";
    }
  }

  async function reveal() {
    if (!exported) return;
    const core = await import("@tauri-apps/api/core").catch(() => null);
    await core?.invoke("reveal_export", { path: exported.path }).catch((e: unknown) => (error = String(e)));
  }

  const weekLabel = (k: string) => t("ui.lookback.week", { week: Number(k.slice(6)), year: k.slice(0, 4) });
  const monthLabel = (k: string) => fmtDate(`${k}-15`, { month: "long", year: "numeric" });

  onMount(() => {
    from = oldest ?? "";
    to = newest ?? "";
    load();
  });
</script>

<section class="page lookback gutter" aria-label={t("ui.app.lookback")}>
  <h1 class="page-title">{t("ui.app.lookback")}</h1>
  <p class="lede">{t("ui.lookback.lede")}</p>
  {#if error}<p class="notice err" role="alert">{error}</p>{/if}

  <fieldset class="group" data-testid="shelf">
    <legend>{t("ui.lookback.proud")}</legend>
    {#if !shelf.length}
      <p class="hint">{t("ui.lookback.proud_empty")}</p>
    {/if}
    <div class="shelf">
    {#each shelf as s, i (s.date + (s.beat_id ?? ""))}
      <button type="button" class="moment" style="--r:{[-1.5, 1.2, -0.8, 1.6][i % 4]}deg" onclick={() => onopen?.(s.date)}>
        <span class="eyebrow">★ {shortDate(s.date)}{s.time ? ` · ${s.time}` : ""} · {t("ui.lookback.episode", { n: s.episode_no })}</span>
        <b>{s.heading ?? s.title}</b>
        <span>{s.heading ? s.excerpt : s.dek}</span>
      </button>
    {/each}
    </div>
  </fieldset>

  {#if periods}
    <fieldset class="group" data-testid="periods">
      <legend>{t("ui.lookback.periods")}</legend>
      <div class="chips">
        {#each periods.years as y (y.key)}<button type="button" class="btn" data-period="year-{y.key}" disabled={busy !== ""} onclick={() => show("year", y.key)}>{t("ui.lookback.season", { year: y.key })} ({y.episodes})</button>{/each}
      </div>
      <div class="chips">
        {#each periods.months as m (m.key)}<button type="button" class="btn" data-period="month-{m.key}" disabled={busy !== ""} onclick={() => show("month", m.key)}>{monthLabel(m.key)} ({m.episodes})</button>{/each}
      </div>
      <div class="chips">
        {#each periods.weeks.slice(0, 12) as w (w.key)}<button type="button" class="btn" data-period="week-{w.key}" disabled={busy !== ""} onclick={() => show("week", w.key)}>{weekLabel(w.key)} ({w.episodes})</button>{/each}
      </div>
      {#if busy && busy !== "export"}<p class="hint" role="status">{t("ui.lookback.writing")}</p>{/if}
      {#if summary}
        <article class="recap" data-testid="summary" data-kind={summary.kind}>
          <div class="eyebrow">{summary.kind === "year" ? t("ui.lookback.finale") : summary.label} · {t("ui.lookback.episodes", { count: summary.episode_count })} · {t("ui.lookback.on_screen", { time: summary.screen_time })}</div>
          <h2>{summary.title}</h2>
          <p>{summary.arc}</p>
          <dl>
            {#if summary.best_focus}<dt>{t("ui.lookback.best_day")}</dt><dd><button type="button" class="linkish" onclick={() => onopen?.(summary!.best_focus!.date)}>{summary.best_focus.title}</button> · {t("ui.lookback.of_focus", { time: summary.best_focus.longest_focus })}</dd>{/if}
            {#if summary.biggest_comeback}<dt>{t("ui.lookback.comeback")}</dt><dd><button type="button" class="linkish" onclick={() => onopen?.(summary!.biggest_comeback!.date)}>{summary.biggest_comeback.title}</button></dd>{/if}
            {#if summary.recurring_cast.length}<dt>{t("ui.lookback.cast")}</dt><dd>{summary.recurring_cast.map((c) => `${c.name} (${c.episodes})`).join(", ")}</dd>{/if}
            {#if summary.proud_moments.length}<dt>{t("ui.lookback.proud")}</dt><dd>{summary.proud_moments.map((p) => p.heading ?? p.title).join(" · ")}</dd>{/if}
          </dl>
          <p class="hint">{summary.writer === "template" ? t("ui.lookback.by_template") : t("ui.lookback.by_writer", { writer: summary.writer })}</p>
        </article>
      {/if}
    </fieldset>
  {/if}

  <fieldset class="group" data-testid="export">
    <legend>{t("ui.lookback.export")}</legend>
    <div class="grid2">
      <div><label for="x-from">{t("ui.lookback.from")}</label><input id="x-from" type="date" bind:value={from} /></div>
      <div><label for="x-to">{t("ui.lookback.to")}</label><input id="x-to" type="date" bind:value={to} /></div>
    </div>
    <label for="x-format">{t("ui.lookback.as")}</label>
    <select id="x-format" bind:value={format}>
      <option value="pdf">{t("ui.lookback.pdf")}</option>
      <option value="md">{t("ui.lookback.md")}</option>
      <option value="json">{t("ui.lookback.json")}</option>
    </select>
    <div class="row"><button type="button" class="btn primary" data-action="export" disabled={!from || !to || busy !== ""} onclick={doExport}>{busy === "export" ? t("ui.lookback.exporting") : t("ui.lookback.export")}</button></div>
    {#if exported}
      <p class="result" role="status" data-testid="exported">{t("ui.lookback.saved", { count: exported.episodes ?? 0, path: exported.path, pages: exported.pages ? t("ui.lookback.pages", { count: exported.pages }) : "" })}</p>
      <button type="button" class="btn" onclick={reveal}>{t("ui.lookback.reveal")}</button>
    {/if}
  </fieldset>
</section>

<style>
  .lookback { max-width: 1040px; margin: 0 auto; }
  .lookback :global(.group) { border: 1px solid var(--rule); border-radius: 14px; padding: 22px; margin: 0 0 24px; }
  .lookback :global(.group > legend) { float: none; width: auto; padding: 0 8px; margin-left: -8px; font-size: 18px; font-weight: 700; }
  .shelf { display: grid; grid-template-columns: repeat(auto-fill, minmax(min(100%, 220px), 1fr)); gap: 20px; margin-top: 8px; }
  .moment { display: grid; gap: 6px; text-align: left; background: var(--frame); color: var(--frame-ink); border: 0; padding: 14px 14px 18px; cursor: pointer; font: inherit;
    box-shadow: var(--shadow); transform: rotate(var(--r, -1deg)); transition: transform .3s ease; align-content: start; }
  .moment:hover, .moment:focus-visible { transform: rotate(0) scale(1.02); }
  .moment .eyebrow { color: #6b6b6b; font-size: 12px; }
  .moment b { font-family: var(--hand); font-weight: 600; font-size: 24px; line-height: 1.1; }
  .moment span:last-child { font-size: 13.5px; color: #555; display: -webkit-box; -webkit-line-clamp: 3; line-clamp: 3; -webkit-box-orient: vertical; overflow: hidden; }
  .chips { display: flex; flex-wrap: wrap; gap: 6px; margin-top: 8px; }
  .recap { margin-top: 18px; border-top: 1px solid var(--rule); padding-top: 14px; }
  .recap h2 { font-weight: 700; font-size: 24px; letter-spacing: -.015em; margin: 6px 0; }
  .recap p { font-family: var(--serif); font-size: 18px; line-height: 1.6; }
  .recap dl { display: grid; grid-template-columns: max-content 1fr; gap: 6px 14px; font-size: 14px; }
  .recap dt { font-size: 12.5px; color: var(--ink-2); padding-top: 2px; }
  .recap dd { margin: 0; }
</style>
