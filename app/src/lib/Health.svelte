<script lang="ts">
  import { onMount } from "svelte";
  import { collector, health, listEpisodes, morningCheck, onAppEvent, pauseTracking, resumeTracking, runJob, soulList } from "./api";
  import { msg, t, tm, type Msg } from "./i18n.svelte";
  import type { CollectorState, HealthCheck, MorningAnswer } from "./settings-types";
  import { BUILTIN_VOICES, type Soul, type Voice } from "./types";
  import { anyPaused, pauseLine, SCOPES, type PauseScope } from "./pause";

  let { onepisode }: { onepisode?: (date: string | null) => void } = $props();

  let checks: HealthCheck[] = $state([]);
  let col: CollectorState | null = $state(null);
  let loading = $state(false);
  let loadError: Msg | string = $state("");
  let job: { title: string; lines: string[]; done: boolean; code: number | null; error: Msg | string } | null = $state(null);
  let newest: string | null = $state(null);
  let voice: Voice = $state("coach");
  let morning: MorningAnswer | null = $state(null);
  let morningBusy = $state(false);
  let souls: Soul[] = $state([]);

  const morningText = (m: MorningAnswer) =>
    t(`ui.health.morning_${m.action}`, { date: m.date, at: m.due_local?.slice(11), time: m.morning_time, title: m.title ?? "", message: m.message ?? "" });

  /** 0.16: what Pause applies to (PC + phone by default). */
  let scope: PauseScope = $state("both");

  async function checkMorning() {
    morningBusy = true;
    try {
      morning = await morningCheck();
    } catch (e) {
      loadError = String(e);
    } finally {
      morningBusy = false;
    }
  }

  async function pause(minutes: number | null) {
    try {
      col = minutes === -1 ? await resumeTracking("both") : await pauseTracking(minutes, scope);
    } catch (e) {
      loadError = String(e);
    }
  }

  async function refresh() {
    loading = true;
    loadError = "";
    try {
      const [h, c, eps, sl] = await Promise.all([health(), collector("status"), listEpisodes().catch(() => []), soulList().catch(() => null)]);
      souls = sl?.souls.filter((s) => !s.builtin) ?? [];
      checks = h.checks;
      col = c;
      newest = eps[0]?.story_date ?? null;
    } catch (e) {
      loadError = String(e);
    } finally {
      loading = false;
    }
  }

  async function setCollector(action: "start" | "stop") {
    try {
      col = await collector(action);
      if (action === "start" && !col.running) loadError = msg("ui.health.collector_not_started", { log: col.log });
    } catch (e) {
      loadError = String(e);
    }
  }

  async function build(title: string, args: string[], openAfter: string | null) {
    job = { title, lines: [], done: false, code: null, error: "" };
    try {
      const r = await runJob(args, (l) => job && (job.lines = [...job.lines, l]));
      job.code = r.code;
      job.error = r.code === 0 ? "" : (r.stderr || "").trim() || msg("ui.errors.stopped", { code: r.code });
    } catch (e) {
      job.code = 1;
      job.error = String(e);
    } finally {
      job.done = true;
      await refresh();
      if (job.code === 0) onepisode?.(openAfter);
    }
  }

  onMount(() => {
    refresh();
    const un = onAppEvent<CollectorState>("tracking", (c) => (col = c));
    const um = onAppEvent<MorningAnswer>("morning", (m) => (morning = m));
    return () => { un.then((f) => f()); um.then((f) => f()); };
  });
</script>

<section class="col page" aria-label={t("ui.health.title")}>
  <h1 class="page-title">{t("ui.health.title")}</h1>
  <div class="row"><button type="button" class="btn" onclick={refresh} disabled={loading}>{loading ? t("ui.common.checking") : t("ui.common.check_again")}</button></div>
  {#if loadError}<p class="notice err" role="alert">{tm(loadError)}</p>{/if}

  <ul class="checks">
    <li class="check {col ? (col.running ? 'ok' : 'fail') : 'warn'}">
      <span class="dot" aria-hidden="true"></span>
      <div>
        <b>{t("ui.health.collector")}</b>
        <p>{col ? (col.running ? t("ui.health.collector_running") : t("ui.health.collector_stopped")) : t("ui.common.checking")}</p>
        {#if col && !col.running}<p class="fix">{t("ui.health.collector_fix")}</p>{/if}
        {#if col?.restarts}<p class="fix" data-testid="restarts">{t("ui.health.restarted", { count: col.restarts })}</p>{/if}
      </div>
      <div class="actions">
        {#if col?.running}
          <button type="button" class="btn" data-action="collector-stop" onclick={() => setCollector("stop")}>{t("ui.health.stop")}</button>
        {:else}
          <button type="button" class="btn primary" data-action="collector-start" onclick={() => setCollector("start")}>{t("ui.health.start")}</button>
        {/if}
      </div>
    </li>
    <li class="check {anyPaused(col) ? 'warn' : 'ok'}" data-testid="tracking">
      <span class="dot" aria-hidden="true"></span>
      <div>
        <b>{t("ui.health.tracking")}</b>
        <p>{col && anyPaused(col) ? t("ui.health.paused_text", { label: pauseLine(col) }) : t("ui.health.tracking_on")}</p>
        {#if col?.phone_paused && !col?.phone_paired}<p class="fix">{t("ui.pause.no_phone")}</p>{:else if col?.phone_paused}<p class="fix">{t("ui.pause.phone_later")}</p>{/if}
        {#if !(col?.paused && col?.phone_paused)}
          <div class="scopes" role="radiogroup" aria-label={t("ui.pause.scope_label")} data-testid="pause-scope">
            {#each SCOPES as s (s)}
              <button type="button" role="radio" class="chip" aria-checked={scope === s} data-scope={s} onclick={() => (scope = s)}>{t(`ui.pause.scope_${s}`)}</button>
            {/each}
          </div>
        {/if}
      </div>
      <div class="actions wrap">
        {#if anyPaused(col)}
          <button type="button" class="btn primary" data-action="resume" onclick={() => pause(-1)}>{t("ui.health.resume")}</button>
        {/if}
        {#if !(col?.paused && col?.phone_paused)}
          <button type="button" class="btn" data-action="pause15" onclick={() => pause(15)}>{t("ui.health.pause15")}</button>
          <button type="button" class="btn" data-action="pause60" onclick={() => pause(60)}>{t("ui.health.pause60")}</button>
          <button type="button" class="btn" data-action="pause" onclick={() => pause(null)}>{t("ui.health.pause_forever")}</button>
        {/if}
      </div>
    </li>
    {#each checks as c (c.id)}
      <li class="check {c.status}">
        <span class="dot" aria-hidden="true"></span>
        <div>
          <b>{c.label}</b>
          <p>{c.detail}</p>
          {#if c.fix}<p class="fix">{c.fix}</p>{/if}
          {#if c.more}<details class="more" data-testid="build-details"><summary>{t("ui.health.build_details")}</summary><pre class="log">{c.more}</pre></details>{/if}
        </div>
        {#if c.retry}
          <div class="actions">
            <button type="button" class="btn primary" data-action="build-retry" disabled={job !== null && !job.done} onclick={() => build(t("ui.health.job_yesterday"), ["run", "--date", c.retry!, "--force"], c.retry!)}>{job !== null && !job.done ? t("ui.health.try_again_busy") : t("ui.health.try_again")}</button>
          </div>
        {/if}
      </li>
    {/each}
  </ul>

  <fieldset class="group" data-testid="morning">
    <legend>{t("ui.health.morning")}</legend>
    <p class="hint">{t("ui.health.morning_hint")}</p>
    <div class="row">
      <button type="button" class="btn" data-action="morning-check" onclick={checkMorning} disabled={morningBusy}>{morningBusy ? t("ui.common.checking") : t("ui.health.morning_check")}</button>
    </div>
    {#if morning}<p class="result" role="status" data-action={morning.action}>{morningText(morning)}</p>{/if}
  </fieldset>

  <fieldset class="group">
    <legend>{t("ui.health.build")}</legend>
    <div class="row">
      <button type="button" class="btn primary" data-action="build-today" disabled={job !== null && !job.done} onclick={() => build(t("ui.health.job_today"), ["run", "--date", "today", "--force"], null)}>{t("ui.health.build_today")}</button>
      <button type="button" class="btn" data-action="build-yesterday" disabled={job !== null && !job.done} onclick={() => build(t("ui.health.job_yesterday"), ["run", "--date", "yesterday", "--force"], null)}>{t("ui.health.build_yesterday")}</button>
    </div>
    {#if newest}
      <div class="row">
        <label for="h-voice">{t("ui.health.rewrite_label", { date: newest })}</label>
        <select id="h-voice" bind:value={voice}>
          {#each BUILTIN_VOICES as v (v)}<option value={v}>{t(`ui.voices.${v}`)}</option>{/each}
          {#each souls as s (s.slug)}<option value={s.slug}>{s.name}</option>{/each}
        </select>
        <button type="button" class="btn" data-action="rewrite" disabled={job !== null && !job.done} onclick={() => build(t("ui.health.job_rewrite", { voice }), ["episode", "--date", newest!, "--voice", voice], newest)}>{t("ui.health.rewrite")}</button>
      </div>
    {/if}
    <p class="hint">{t("ui.health.local_hint")}</p>
    {#if job}
      <div class="job" aria-live="polite">
        <p><b>{job.title}</b> — {job.done ? (job.code === 0 ? t("ui.health.job_done") : t("ui.health.job_failed")) : t("ui.health.job_working")}</p>
        <pre class="log">{job.lines.join("\n")}</pre>
        {#if job.error}<p class="notice err" role="alert">{tm(job.error)}</p>{/if}
      </div>
    {/if}
  </fieldset>
</section>

<style>
  .scopes { display: flex; gap: 6px; flex-wrap: wrap; margin-top: 6px; }
  .chip { border: 1px solid var(--rule-2); background: none; color: var(--ink); border-radius: 999px; padding: 3px 10px; font: inherit; font-size: 13px; cursor: pointer; }
  .chip[aria-checked="true"] { background: var(--accent-soft); border-color: var(--rail); font-weight: 600; }
</style>
