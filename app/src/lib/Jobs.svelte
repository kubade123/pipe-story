<script lang="ts">
  // The jobs pill in the header (expands to the list) and the toasts when a job ends.
  import { onMount } from "svelte";
  import { onAppEvent } from "./api";
  import { t } from "./i18n.svelte";
  import { heavyActive, heavyState, loadHeavy, pauseAllHeavy, pauseHeavy, removeHeavy, resumeHeavy, setHeavyWhen } from "./heavyStore.svelte";
  import { dismissJob, dismissToast, jobs, jobText } from "./jobsStore.svelte";
  import type { HeavyJob } from "./settings-types";

  let open = $state(false);
  const WHEN = ["idle_or_ac", "idle", "ac", "always"] as const;
  const hv = $derived(heavyActive());
  const hvText = (j: HeavyJob) => (j.pct != null && j.state === "running" ? `${j.label} · ${Math.round(j.pct)}%` : j.label);

  onMount(() => {
    loadHeavy();
    const un = onAppEvent("heavy", () => loadHeavy());
    return () => { Promise.resolve(un).then((f) => f?.()); };
  });
  // while the list is open, keep it fresh
  $effect(() => {
    if (!open) return;
    loadHeavy();
    const h = setInterval(loadHeavy, 5000);
    return () => clearInterval(h);
  });
  const active = $derived(jobs.list.filter((j) => j.state === "queued" || j.state === "running"));
  const failed = $derived(jobs.list.some((j) => j.state === "failed"));
  const first = $derived(active[0]);
</script>

{#if jobs.list.length || hv.length}
  <div class="jobs">
    <button type="button" class="pill" class:err={!active.length && failed} aria-expanded={open} aria-haspopup="true" data-testid="jobs-pill" onclick={() => (open = !open)}>
      {#if active.length}<i class="spin" aria-hidden="true"></i>{/if}
      <span>{active.length ? (active.length === 1 && first ? jobText(first) : t("ui.jobs.running", { count: active.length })) : failed ? t("ui.jobs.failed") : hv.length && !jobs.list.length ? `${t("ui.jobs.heavy")} · ${hv.length}` : t("ui.jobs.done")}</span>
    </button>
    {#if open}
      <div class="panel" role="region" aria-label={t("ui.jobs.title")} data-testid="jobs-list">
        <b>{t("ui.jobs.title")}</b>
        <ul>
          {#each jobs.list as j (j.id)}
            <li class={j.state}>
              {#if j.state === "running" || j.state === "queued"}<i class="spin" aria-hidden="true"></i>{:else}<span class="mark" aria-hidden="true">{j.state === "done" ? "✓" : "!"}</span>{/if}
              <span class="txt">{jobText(j)}</span>
              {#if j.pct != null && j.state === "running"}<progress max="100" value={j.pct} aria-label={j.label}></progress>{/if}
              {#if j.state === "done" || j.state === "failed"}<button type="button" class="x" aria-label={t("ui.jobs.dismiss")} onclick={() => dismissJob(j.id)}>×</button>{/if}
            </li>
          {/each}
        </ul>
        <div class="heavy" data-testid="heavy-jobs">
          <b>{t("ui.jobs.heavy")}</b>
          {#if heavyState.paused_all}<p class="hint">{t("ui.jobs.heavy_all_paused")}</p>
          {:else if heavyState.blocked && heavyState.jobs.some((j) => j.state === "queued")}<p class="hint">{t("ui.jobs.heavy_blocked", { why: heavyState.blocked })}</p>{/if}
          {#if heavyState.jobs.length}
            <ul>
              {#each heavyState.jobs as j (j.id)}
                <li class={j.state} data-heavy-state={j.state}>
                  {#if j.state === "running"}<i class="spin" aria-hidden="true"></i>{:else}<span class="mark" aria-hidden="true">{j.state === "done" ? "✓" : j.state === "failed" ? "!" : j.state === "paused" ? "❚❚" : "…"}</span>{/if}
                  <span class="txt">{hvText(j)} · {t(`ui.jobs.heavy_state_${j.state}`)}{j.state === "failed" && j.error ? ` — ${j.error}` : ""}</span>
                  {#if j.state === "queued" || j.state === "running"}<button type="button" class="lnk" data-action="heavy-pause" onclick={() => pauseHeavy(j.id)}>{t("ui.jobs.heavy_pause")}</button>
                  {:else if j.state === "paused"}<button type="button" class="lnk" data-action="heavy-resume" onclick={() => resumeHeavy(j.id)}>{t("ui.jobs.heavy_resume")}</button>
                  {:else}<button type="button" class="x" aria-label={t("ui.jobs.heavy_remove")} onclick={() => removeHeavy(j.id)}>×</button>{/if}
                  {#if j.pct != null && j.state === "running"}<progress max="100" value={j.pct} aria-label={j.label}></progress>{/if}
                </li>
              {/each}
            </ul>
          {:else}<p class="hint">{t("ui.jobs.heavy_none")}</p>{/if}
          <div class="hrow">
            <button type="button" class="btn" data-action="heavy-pause-all" onclick={() => pauseAllHeavy(!heavyState.paused_all)}>{heavyState.paused_all ? t("ui.jobs.heavy_resume_all") : t("ui.jobs.heavy_pause_all")}</button>
            <label>{t("ui.jobs.heavy_when")}
              <select data-testid="heavy-when" value={heavyState.settings.when} onchange={(e) => setHeavyWhen(e.currentTarget.value)}>
                {#each WHEN as w (w)}<option value={w}>{t(`ui.jobs.heavy_when_${w}`)}</option>{/each}
              </select>
            </label>
          </div>
        </div>
      </div>
    {/if}
  </div>
{/if}

<div class="toasts" aria-live="polite">
  {#each jobs.toasts as j (j.id)}
    <div class="toast {j.state}" role={j.state === "failed" ? "alert" : "status"} data-testid="job-toast">
      <span>{j.state === "failed" ? t("ui.jobs.failed_toast", { label: j.label }) + (j.error ? ` — ${j.error}` : "") : t("ui.jobs.finished", { label: j.label })}</span>
      <button type="button" class="x" aria-label={t("ui.jobs.dismiss")} onclick={() => dismissToast(j.id)}>×</button>
    </div>
  {/each}
</div>

<style>
  .jobs { position: relative; }
  .pill { display: inline-flex; align-items: center; gap: 8px; height: 32px; padding: 0 12px; border-radius: 999px; border: 1px solid var(--rail); background: transparent; color: var(--ink); font-size: 13px; max-width: 260px; }
  .pill span { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .pill.err { border-color: #c0392b; color: #c0392b; }
  .spin { width: 12px; height: 12px; border-radius: 50%; border: 2px solid var(--rail); border-right-color: transparent; animation: sp .8s linear infinite; flex: none; }
  @keyframes sp { to { transform: rotate(360deg); } }
  @media (prefers-reduced-motion: reduce) { .spin { animation-duration: 3s; } }
  .panel { position: absolute; right: 0; top: 40px; z-index: 40; width: min(360px, 92vw); background: var(--paper); color: var(--ink); border: 1px solid var(--rail); border-radius: 10px; padding: 10px 12px; box-shadow: 0 8px 24px rgba(0,0,0,.25); display: grid; gap: 8px; }
  ul { list-style: none; margin: 0; padding: 0; display: grid; gap: 8px; }
  li { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; font-size: 13px; }
  li .txt { flex: 1 1 0; min-width: 0; overflow-wrap: anywhere; }
  li.failed .txt, li.failed .mark { color: #c0392b; }
  li.done .mark { color: var(--rail); }
  progress { width: 100%; height: 6px; }
  .heavy { display: grid; gap: 8px; border-top: 1px solid var(--rail); padding-top: 8px; }
  .heavy .hint { margin: 0; font-size: 12px; color: var(--ink-3); }
  .hrow { display: grid; gap: 8px; font-size: 13px; }
  .hrow label { display: grid; gap: 4px; }
  .lnk { background: none; border: 0; color: inherit; text-decoration: underline; font: inherit; font-size: 12px; cursor: pointer; padding: 0 4px; }
  .x { background: none; border: 0; color: inherit; font-size: 16px; cursor: pointer; padding: 0 4px; }
  .toasts { position: fixed; right: 16px; bottom: 16px; z-index: 60; display: grid; gap: 8px; max-width: min(380px, 92vw); }
  .toast { display: flex; gap: 10px; align-items: center; justify-content: space-between; background: var(--paper); color: var(--ink); border: 1px solid var(--rail); border-left-width: 4px; border-radius: 8px; padding: 10px 12px; font-size: 13px; box-shadow: 0 6px 18px rgba(0,0,0,.25); }
  .toast.failed { border-color: #c0392b; }
</style>
