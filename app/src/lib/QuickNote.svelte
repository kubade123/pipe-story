<script lang="ts">
  // The quick-note window (the system-wide shortcut, quickNoteStore.svelte.ts): type a note, or hold the
  // button to record a voice note, for the current story day; it saves through the usual notes path
  // (pipestory notes add) and closes. Nothing leaves the PC.
  import { onMount } from "svelte";
  import { notesAddText, notesAddVoice, notesList, notesProcess, voiceSetup, voiceStatus, writeNoteAudio } from "./api";
  import { extFor, MAX_SECONDS, mmss, newStem, startRecording, toBase64, toWav16k, type Recorder } from "./audio";
  import { msg, t, tm, type Msg } from "./i18n.svelte";
  import type { VoiceStatus } from "./types";
  import { closeQuickNote } from "./quickNoteStore.svelte";

  let date = $state("");
  let text = $state("");
  let phase: "idle" | "recording" | "saving" | "done" = $state("idle");
  let status: Msg | string = $state("");
  let error: Msg | string = $state("");
  let elapsed = $state(0);
  let rec: Recorder | null = null;
  let tick: ReturnType<typeof setInterval> | undefined;
  let area: HTMLTextAreaElement | undefined = $state();
  let needModel: VoiceStatus | null = $state(null);
  let download: { pct: number } | null = $state(null);
  let closing: ReturnType<typeof setTimeout> | undefined;

  const MIN_SECONDS = 1;

  async function saveText() {
    const body = text.trim();
    if (!body || phase !== "idle" || !date) return;
    phase = "saving";
    error = "";
    status = msg("ui.quicknote.saving");
    try {
      const r = await notesAddText(date, body);
      if (!r.ok) throw new Error(r.message);
      finish();
    } catch (e) {
      error = msg("ui.quicknote.failed", { error: e instanceof Error ? e.message : String(e) });
      phase = "idle";
      status = "";
    }
  }

  function finish() {
    phase = "done";
    status = msg("ui.quicknote.saved");
    closing = setTimeout(closeQuickNote, 700);
  }

  async function start() {
    if (phase !== "idle" || !date) return;
    error = "";
    try {
      rec = await startRecording(MAX_SECONDS, () => stop());
      phase = "recording";
      elapsed = 0;
      tick = setInterval(() => (elapsed = Math.round((Date.now() - (rec?.started ?? Date.now())) / 1000)), 250);
    } catch (e) {
      error = msg("ui.quicknote.no_mic", { error: e instanceof Error ? e.message : String(e) });
      phase = "idle";
    }
  }

  async function stop() {
    if (!rec || phase !== "recording") return;
    clearInterval(tick);
    const r0 = rec;
    rec = null;
    phase = "saving";
    status = msg("ui.quicknote.saving");
    try {
      const r = await r0.stop();
      if (r.seconds < MIN_SECONDS) { phase = "idle"; status = ""; return; } // a tap, not a note
      const stem = newStem();
      const ext = extFor(r.mime);
      const buf = await r.blob.arrayBuffer();
      await writeNoteAudio(date, stem, ext, toBase64(new Uint8Array(buf)));
      await writeNoteAudio(date, stem, "16k.wav", toBase64(await toWav16k(buf)));
      const a = await notesAddVoice(date, stem, `${stem}.${ext}`, Math.max(1, r.seconds));
      if (!a.ok) throw new Error(a.message);
      status = msg("ui.notes.listening");
      phase = "done";
      // transcribed on this PC while the window is still open (Esc closes it; the note is already saved)
      await notesProcess(date, () => {}).catch(() => null);
      finish();
    } catch (e) {
      error = msg("ui.quicknote.failed", { error: e instanceof Error ? e.message : String(e) });
      phase = "idle";
      status = "";
    }
  }

  function holdKey(e: KeyboardEvent, down: boolean) {
    if (e.key !== " ") return;
    e.preventDefault();
    if (down) { if (!e.repeat) start(); } else stop();
  }

  function onkeydown(e: KeyboardEvent) {
    if (e.key === "Escape") { e.preventDefault(); rec?.cancel(); clearInterval(tick); closeQuickNote(); }
    else if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) { e.preventDefault(); saveText(); }
  }

  async function getModel() {
    if (!needModel) return;
    error = "";
    download = { pct: 0 };
    try {
      const st = await voiceSetup(needModel.model, (e) => (download = { pct: Number(e.pct ?? 0) }));
      if (!st.ready) throw new Error(st.message || t("ui.notes.model_not_ready"));
      needModel = null;
    } catch (e) {
      error = String(e);
    }
    download = null;
  }

  onMount(() => {
    voiceStatus().then((v) => (needModel = v.ready ? null : v)).catch(() => {});
    area?.focus();
    notesList("today").then((r) => (date = r.date)).catch((e) => (error = String(e)));
    return () => { clearInterval(tick); clearTimeout(closing); rec?.cancel(); };
  });
</script>

<svelte:window {onkeydown} />
<main class="qn" data-testid="quicknote">
  <h1>{t("ui.quicknote.title")}</h1>
  <p class="dek">{date ? t("ui.quicknote.dek", { date }) : ""}</p>
  <textarea bind:this={area} bind:value={text} rows="5" placeholder={t("ui.quicknote.placeholder")} aria-label={t("ui.quicknote.title")}
    disabled={phase !== "idle"} data-testid="quicknote-text"></textarea>
  <div class="row">
    <button type="button" class="btn hold" class:rec={phase === "recording"} disabled={!date || (phase !== "idle" && phase !== "recording")}
      aria-describedby="qn-hint" data-testid="quicknote-hold"
      onpointerdown={(e) => { (e.currentTarget as HTMLElement).setPointerCapture?.(e.pointerId); start(); }} onpointerup={stop} onpointercancel={stop}
      onkeydown={(e) => holdKey(e, true)} onkeyup={(e) => holdKey(e, false)}>
      {phase === "recording" ? t("ui.quicknote.recording", { time: mmss(elapsed) }) : t("ui.quicknote.hold")}
    </button>
    <span class="grow"></span>
    <button type="button" class="btn primary" disabled={!text.trim() || phase !== "idle" || !date} onclick={saveText} data-testid="quicknote-save">{t("ui.quicknote.save")}</button>
  </div>
  <p class="hint" id="qn-hint">{t("ui.quicknote.hold_hint")} {t("ui.quicknote.close_hint")}</p>
  {#if needModel}
    <div class="need" data-testid="quicknote-need-model">
      <p class="hint">{t("ui.quicknote.need_model")}</p>
      {#if download}<progress max="100" value={download.pct}></progress>
      {:else}<button type="button" class="btn" data-testid="quicknote-download-model" onclick={getModel}>{t("ui.quicknote.need_model_btn", { mb: needModel.download_mb })}</button>{/if}
    </div>
  {/if}
  {#if error}<p class="err" role="alert">{tm(error)}</p>{:else if status}<p class="ok" role="status">{tm(status)}</p>{/if}
</main>

<style>
  .qn { padding: 16px 18px; display: grid; gap: 8px; height: 100vh; box-sizing: border-box; grid-template-rows: auto auto 1fr auto auto auto auto; }
  h1 { margin: 0; font-size: 16px; }
  .dek { margin: 0; color: var(--ink-3); font-size: 13px; min-height: 1.2em; }
  textarea { width: 100%; box-sizing: border-box; resize: none; border: 1px solid var(--rule-2); border-radius: 10px; padding: 10px 12px; background: var(--paper); color: var(--ink); font: inherit; font-size: 15px; min-height: 0; }
  textarea:focus { outline: 2px solid var(--rail); outline-offset: 0; }
  .row { display: flex; gap: 8px; align-items: center; }
  .grow { flex: 1; }
  .hold { touch-action: none; user-select: none; }
  .hold.rec { background: var(--a-3); color: #fff; border-color: transparent; }
  .hint { margin: 0; font-size: 12px; color: var(--ink-3); }
  .need { display: grid; gap: 6px; justify-items: start; }
  .err { margin: 0; color: var(--a-3); font-size: 13px; }
  .ok { margin: 0; color: var(--ink-2); font-size: 13px; }
</style>
