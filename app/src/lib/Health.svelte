<script lang="ts">
  import { onMount } from "svelte";
  import { collector, health, listEpisodes, morningCheck, onAppEvent, pauseTracking, resumeTracking, runJob } from "./api";
  import type { CollectorState, HealthCheck, MorningAnswer } from "./settings-types";
  import type { Voice } from "./types";

  let { onepisode }: { onepisode?: (date: string | null) => void } = $props();

  let checks: HealthCheck[] = $state([]);
  let col: CollectorState | null = $state(null);
  let loading = $state(false);
  let loadError = $state("");
  let job: { title: string; lines: string[]; done: boolean; code: number | null; error: string } | null = $state(null);
  let newest: string | null = $state(null);
  let voice: Voice = $state("coach");
  let morning: MorningAnswer | null = $state(null);
  let morningBusy = $state(false);

  const MORNING_TEXT: Record<string, (m: MorningAnswer) => string> = {
    not_setup: () => "Finish the setup first.",
    not_due: (m) => `Yesterday's episode (${m.date}) will be built at ${m.due_local?.slice(11)}.`,
    exists: (m) => `Yesterday's episode (${m.date}) is ready. Next build tomorrow at ${m.morning_time}.`,
    no_data: (m) => `Nothing was recorded on ${m.date}, so there is no episode for it.`,
    built: (m) => `Built yesterday's episode (${m.date}): ${m.title ?? ""}`,
    failed: (m) => `Building ${m.date} failed; PipeStory tries again in 30 minutes. ${m.message ?? ""}`,
  };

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
      col = minutes === -1 ? await resumeTracking() : await pauseTracking(minutes);
    } catch (e) {
      loadError = String(e);
    }
  }

  async function refresh() {
    loading = true;
    loadError = "";
    try {
      const [h, c, eps] = await Promise.all([health(), collector("status"), listEpisodes().catch(() => [])]);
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
      if (action === "start" && !col.running) loadError = `The collector did not start. Its log: ${col.log}`;
    } catch (e) {
      loadError = String(e);
    }
  }

  async function build(title: string, args: string[], openAfter: string | null) {
    job = { title, lines: [], done: false, code: null, error: "" };
    try {
      const r = await runJob(args, (l) => job && (job.lines = [...job.lines, l]));
      job.code = r.code;
      job.error = r.code === 0 ? "" : (r.stderr || "").trim() || `stopped with code ${r.code}`;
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

<section class="col page" aria-label="Health check">
  <h1 class="page-title">Health check</h1>
  <div class="row"><button type="button" class="btn" onclick={refresh} disabled={loading}>{loading ? "Checking…" : "Check again"}</button></div>
  {#if loadError}<p class="notice err" role="alert">{loadError}</p>{/if}

  <ul class="checks">
    <li class="check {col ? (col.running ? 'ok' : 'fail') : 'warn'}">
      <span class="dot" aria-hidden="true"></span>
      <div>
        <b>Collector</b>
        <p>{col ? (col.running ? "Running: your screen activity is being recorded." : "Not running: nothing is recorded right now.") : "checking…"}</p>
        {#if col && !col.running}<p class="fix">Start it to record today. PipeStory keeps it running (and restarts it if it stops) while the app is in the tray.</p>{/if}
        {#if col?.restarts}<p class="fix" data-testid="restarts">Restarted {col.restarts} time{col.restarts === 1 ? "" : "s"} since PipeStory started.</p>{/if}
      </div>
      <div class="actions">
        {#if col?.running}
          <button type="button" class="btn" onclick={() => setCollector("stop")}>Stop</button>
        {:else}
          <button type="button" class="btn primary" onclick={() => setCollector("start")}>Start</button>
        {/if}
      </div>
    </li>
    <li class="check {col?.paused ? 'warn' : 'ok'}" data-testid="tracking">
      <span class="dot" aria-hidden="true"></span>
      <div>
        <b>Tracking</b>
        <p>{col?.paused ? `${col.pause_label}. Paused time is kept as "paused", without app names or titles.` : "On. You can pause it here or from the tray icon."}</p>
      </div>
      <div class="actions wrap">
        {#if col?.paused}
          <button type="button" class="btn primary" onclick={() => pause(-1)}>Resume tracking</button>
        {:else}
          <button type="button" class="btn" onclick={() => pause(15)}>Pause 15 min</button>
          <button type="button" class="btn" onclick={() => pause(60)}>Pause 1 hour</button>
          <button type="button" class="btn" onclick={() => pause(null)}>Pause until resumed</button>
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
        </div>
      </li>
    {/each}
  </ul>

  <fieldset class="group" data-testid="morning">
    <legend>Morning episode</legend>
    <p class="hint">Each morning PipeStory builds yesterday's episode and shows a notification (the time is in Settings). A Windows scheduled task does it if the app is not running.</p>
    <div class="row">
      <button type="button" class="btn" onclick={checkMorning} disabled={morningBusy}>{morningBusy ? "Checking…" : "Check the morning build now"}</button>
    </div>
    {#if morning}<p class="result" role="status" data-action={morning.action}>{(MORNING_TEXT[morning.action] ?? (() => morning?.action ?? ""))(morning)}</p>{/if}
  </fieldset>

  <fieldset class="group">
    <legend>Build an episode</legend>
    <div class="row">
      <button type="button" class="btn primary" disabled={job !== null && !job.done} onclick={() => build("Today's episode", ["run", "--date", "today", "--force"], null)}>Build today's episode</button>
      <button type="button" class="btn" disabled={job !== null && !job.done} onclick={() => build("Yesterday's episode", ["run", "--date", "yesterday", "--force"], null)}>Build yesterday's episode</button>
    </div>
    {#if newest}
      <div class="row">
        <label for="h-voice">Rewrite the newest episode ({newest}) as</label>
        <select id="h-voice" bind:value={voice}><option value="roast">Roast</option><option value="coach">Coach</option><option value="noir">Noir</option></select>
        <button type="button" class="btn" disabled={job !== null && !job.done} onclick={() => build(`Rewriting in ${voice}`, ["episode", "--date", newest!, "--voice", voice], newest)}>Rewrite</button>
      </div>
    {/if}
    <p class="hint">With a local model, writing takes 1-3 minutes.</p>
    {#if job}
      <div class="job" aria-live="polite">
        <p><b>{job.title}</b> — {job.done ? (job.code === 0 ? "done" : "did not finish") : "working…"}</p>
        <pre class="log">{job.lines.join("\n")}</pre>
        {#if job.error}<p class="notice err" role="alert">{job.error}</p>{/if}
      </div>
    {/if}
  </fieldset>
</section>
