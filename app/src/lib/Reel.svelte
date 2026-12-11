<script lang="ts">
  // Story reel (PRD M2, pipeline/pipestory/reel.py): the day's 30-60 s video from its moments,
  // 9:16 (story) or 16:9. It is made on this PC as a heavy job (low priority, when idle or plugged
  // in; Jobs shows its progress). Here: play it, Save (exports/reels/), Open folder (Explorer with
  // the file selected: the way to share it), or "Make reel" when there is none yet.
  import { onDestroy, onMount } from "svelte";
  import { msg, t, tm, type Msg } from "./i18n.svelte";
  import type { ReelStatus } from "./api";

  let { date }: { date: string } = $props();

  type Aspect = "9x16" | "16x9";
  let st = $state<ReelStatus | null>(null);
  let aspect: Aspect = $state("9x16");
  let url = $state("");
  let loading = $state(false);
  let busy = $state(false);
  let status: Msg | string | null = $state(null);
  let saved: Partial<Record<Aspect, string>> = $state({});
  let timer: ReturnType<typeof setInterval> | undefined;

  const job = $derived(st?.job && ["queued", "running", "paused"].includes(st.job.state) ? st.job : null);
  const file = $derived(st?.files?.[aspect]?.file ?? "");
  const secs = $derived(Math.round(st?.files?.[aspect]?.duration ?? 0));

  async function refresh() {
    try {
      const { reelStatus } = await import("./api");
      const prevReady = st?.ready ? JSON.stringify(st.files) : "";
      st = await reelStatus(date);
      if (prevReady && prevReady !== JSON.stringify(st.files)) drop();  // a new reel: load it again
    } catch {
      /* no pipeline answer: the section stays hidden */
    }
    if (job && !timer) timer = setInterval(refresh, 15000);  // a queued job may wait hours for an idle PC
    if (!job && timer) { clearInterval(timer); timer = undefined; }
  }
  onMount(refresh);
  onDestroy(() => { if (timer) clearInterval(timer); drop(); });

  function drop() {
    if (url) URL.revokeObjectURL(url);
    url = "";
  }
  function pick(a: Aspect) {
    if (a === aspect) return;
    aspect = a;
    drop();
  }
  async function play() {
    if (!file || loading) return;
    loading = true;
    status = null;
    try {
      const { reelUrl } = await import("./api");
      url = await reelUrl(date, file);
    } catch (e) {
      status = String((e as Error).message ?? e);
    } finally {
      loading = false;
    }
  }
  async function make() {
    busy = true;
    status = null;
    try {
      const { reelMake } = await import("./api");
      st = await reelMake(date);
      await refresh();
    } catch (e) {
      status = msg("ui.reel.failed", { error: String((e as Error).message ?? e) });
    } finally {
      busy = false;
    }
  }
  async function save() {
    busy = true;
    status = msg("ui.reel.saving");
    try {
      const { reelSave } = await import("./api");
      const r = await reelSave(date, aspect);
      if (!r.ok || !r.path) throw new Error(r.message ?? "");
      saved = { ...saved, [aspect]: r.path };
      status = msg("ui.reel.saved", { path: r.path });
    } catch (e) {
      status = msg("ui.reel.failed", { error: String((e as Error).message ?? e) });
    } finally {
      busy = false;
    }
  }
  async function reveal() {
    const p = saved[aspect];
    if (!p) return;
    const { revealExport } = await import("./api");
    await revealExport(p).catch((e: unknown) => (status = String(e)));
  }
</script>

{#if st?.has_moments || st?.ready}
  <section class="reel" data-testid="reel" aria-label={t("ui.reel.title")}>
    <div class="head">
      <h2 class="eyebrow">{t("ui.reel.title")}</h2>
      {#if st.ready}
        <div class="seg" role="group" aria-label={t("ui.reel.title")}>
          {#each [["9x16", "ui.reel.tall"], ["16x9", "ui.reel.wide"]] as [a, k] (a)}
            <button type="button" aria-pressed={aspect === a} data-aspect={a} onclick={() => pick(a as Aspect)}>{t(k)}</button>
          {/each}
        </div>
      {/if}
    </div>
    {#if st.ready && file}
      <div class="rbody">
        <div class="frame a{aspect}" data-testid="reel-frame">
          {#if url}
            <!-- svelte-ignore a11y_media_has_caption -->
            <video src={url} controls autoplay playsinline data-testid="reel-video"></video>
          {:else}
            <button type="button" class="play" onclick={play} disabled={loading} data-testid="reel-play">
              <span class="tri" aria-hidden="true"></span>
              <span>{loading ? t("ui.reel.loading") : t("ui.reel.play")}{secs ? ` · 0:${String(secs).padStart(2, "0")}` : ""}</span>
            </button>
          {/if}
        </div>
        <div class="rside">
          <p class="note">{t("ui.reel.hint")}</p>
          <div class="row">
            <button type="button" class="btn" disabled={busy} onclick={save} data-testid="reel-save">{t("ui.reel.save")}</button>
            <button type="button" class="btn" disabled={!saved[aspect]} onclick={reveal} data-testid="reel-folder">{t("ui.reel.open_folder")}</button>
          </div>
          {#if st.stale}
            <p class="note">{t("ui.reel.stale")}</p>
            {#if !job}<button type="button" class="btn ghost" disabled={busy} onclick={make} data-testid="reel-remake">{t("ui.reel.remake")}</button>{/if}
          {/if}
        </div>
      </div>
    {:else if !job}
      <p class="note">{t("ui.reel.hint")}</p>
      <button type="button" class="btn" disabled={busy} onclick={make} data-testid="reel-make">{t("ui.reel.make")}</button>
    {/if}
    {#if job}
      <p class="status" role="status" data-testid="reel-job">
        {#if job.state === "running"}{t("ui.reel.making", { pct: Math.round(job.pct ?? 0) })}{:else if job.state === "paused"}{t("ui.reel.paused")}{:else}{t("ui.reel.queued")}{/if}
      </p>
      {#if job.state === "running"}<progress max="100" value={job.pct ?? 0} aria-label={t("ui.reel.title")}></progress>{/if}
    {:else if st.job?.state === "failed" && !st.ready}
      <p class="status err" role="alert">{t("ui.reel.failed", { error: st.job.error })}</p>
    {/if}
    {#if status}<p class="status" role="status" data-testid="reel-status">{tm(status)}</p>{/if}
  </section>
{/if}

<style>
  .reel { margin: 14px 0 8px; }
  .head { display: flex; align-items: center; justify-content: space-between; gap: 10px; margin-bottom: 10px; }
  .eyebrow { margin: 0; font: 600 12px/1.2 var(--sans); letter-spacing: .06em; text-transform: uppercase; color: var(--ink-2); }
  .seg { display: inline-flex; border: 1px solid var(--rule-2); border-radius: 999px; overflow: hidden; }
  .seg button { font: inherit; font-size: 12.5px; border: 0; padding: 5px 12px; background: var(--paper); color: var(--ink-2); cursor: pointer; }
  .seg button[aria-pressed="true"] { background: var(--ink); color: var(--paper); }
  .rbody { display: grid; grid-template-columns: auto minmax(0, 1fr); gap: 16px; align-items: start; }
  .frame { background: #111; border-radius: 10px; overflow: hidden; display: grid; place-items: center; box-shadow: 0 6px 22px rgba(0, 0, 0, .25); }
  .frame.a9x16 { width: 220px; aspect-ratio: 9 / 16; }
  .frame.a16x9 { width: min(440px, 100%); aspect-ratio: 16 / 9; }
  video { width: 100%; height: 100%; display: block; background: #000; }
  .play { display: flex; flex-direction: column; align-items: center; gap: 10px; width: 100%; height: 100%; justify-content: center; border: 0; cursor: pointer;
    background: linear-gradient(160deg, #5a2f7a, #1d1430); color: #fff; font: 600 13px/1.2 var(--sans); }
  .play:disabled { cursor: progress; opacity: .8; }
  .tri { width: 0; height: 0; border-left: 22px solid #fff; border-top: 14px solid transparent; border-bottom: 14px solid transparent; margin-left: 6px; }
  .rside { display: flex; flex-direction: column; gap: 10px; }
  .row { display: flex; flex-wrap: wrap; gap: 8px; }
  .btn { font: inherit; font-size: 13px; border: 1px solid var(--rule-2); border-radius: 999px; padding: 6px 14px; background: var(--paper); color: var(--ink); cursor: pointer; align-self: flex-start; }
  .btn.ghost { color: var(--ink-2); }
  .btn:disabled { opacity: .55; cursor: default; }
  .note, .status { margin: 0 0 8px; font-size: 12.5px; color: var(--ink-2); overflow-wrap: anywhere; }
  .status.err { color: var(--a-3); }
  progress { width: min(320px, 100%); }
  @media (max-width: 560px) { .rbody { grid-template-columns: 1fr; } .frame.a9x16 { width: min(260px, 100%); } }
</style>
