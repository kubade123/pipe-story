<script lang="ts">
  // Director's commentary (M4, PRD §3.1/§5.4): the person's own voice or text
  // notes for one story day, and the recorder. A voice note is saved as
  // Opus/WebM plus a 16 kHz WAV for local transcription (whisper.cpp), then the
  // pipeline writes the scrubbed transcript, mood, promises and corrections.
  import { onMount } from "svelte";
  import TranscriptPlayer from "./TranscriptPlayer.svelte";
  import { jobFor } from "./jobsStore.svelte";
  import {
    notesAddText, notesAddVoice, notesDelete, notesList, notesProcess, readNoteAudio, voiceSetup, voiceStatus, writeNoteAudio,
  } from "./api";
  import { extFor, fromBase64, MAX_SECONDS, mmss, newStem, startRecording, toBase64, toWav16k, type Recorder } from "./audio";
  import { msg, t, tl, tm, type Msg } from "./i18n.svelte";
  import type { Note, NotesSource, VoiceStatus } from "./types";

  // `storyLang`: the commentary heading and its prompts follow the episode's language
  // `source` (phone): read the day's notes from the PC; no recorder, no delete (the phone has its own Note screen)
  let { date, compact = false, storyLang = null, source }: { date: string; compact?: boolean; storyLang?: string | null; source?: NotesSource } = $props();
  const S = $derived(tl(storyLang));

  let list: Note[] = $state([]);
  let mode: "idle" | "recording" | "writing" | "saving" = $state("idle");
  let text = $state("");
  let rec: Recorder | null = null;
  let elapsed = $state(0);
  let tick: ReturnType<typeof setInterval> | undefined;
  let status: Msg | string = $state("");
  let error: Msg | string = $state("");
  let needModel: VoiceStatus | null = $state(null);
  let download: { what: string; pct: number; done: number; total: number } | null = $state(null);
  let listening: Record<string, boolean> = $state({});
  let converting = new Set<string>();


  async function refresh() {
    try {
      list = source ? await source.list(date) : (await notesList(date)).notes;
      error = "";
    } catch (e) {
      error = String(e);
    }
    if (source) return;
    // notes from the phone (m4a) or saved without a WAV: convert here, then transcribe
    const todo = list.filter((n) => n.state === "needs_conversion" && n.audio && !converting.has(n.note_id));
    if (todo.length) {
      for (const n of todo) {
        converting.add(n.note_id);
        try {
          const a = await readNoteAudio(date, n.audio!);
          const wav = await toWav16k(fromBase64(a.data).buffer as ArrayBuffer);
          await writeNoteAudio(date, n.audio!.split(".")[0], "16k.wav", toBase64(wav));
        } catch (e) {
          error = msg("ui.notes.prepare_failed", { error: String(e) });
        }
      }
      await process();
    }
  }

  async function process() {
    status = msg("ui.notes.listening");
    try {
      const r = await notesProcess(date, (e) => { if (e.what === "transcribing") status = msg("ui.notes.transcribing"); });
      if (r.needs_model) {
        needModel = await voiceStatus();
        status = "";
      } else {
        needModel = null;
        status = r.errors.length ? "" : r.transcribed ? msg("ui.notes.transcribed") : "";
        if (r.errors.length) error = r.errors.join(" / ");
      }
    } catch (e) {
      error = String(e);
      status = "";
    }
    list = (await notesList(date).catch(() => ({ notes: list }))).notes;
  }

  async function getModel() {
    if (!needModel) return;
    error = "";
    download = { what: "", pct: 0, done: 0, total: needModel.download_mb };
    try {
      const st = await voiceSetup(needModel.model, (e) => {
        download = { what: String(e.what ?? ""), pct: Number(e.pct ?? 0), done: Number(e.done_mb ?? 0), total: Number(e.total_mb ?? 0) };
      });
      if (!st.ready) throw new Error(st.message || t("ui.notes.model_not_ready"));
      download = null;
      needModel = null;
      await process();
    } catch (e) {
      error = String(e);
      download = null;
    }
  }

  async function record() {
    error = "";
    try {
      rec = await startRecording(MAX_SECONDS, () => stopRecording());
      mode = "recording";
      elapsed = 0;
      tick = setInterval(() => (elapsed = Math.round((Date.now() - (rec?.started ?? Date.now())) / 1000)), 250);
    } catch (e) {
      error = msg("ui.notes.no_mic", { error: e instanceof Error ? e.message : String(e) });
      mode = "idle";
    }
  }

  async function stopRecording() {
    if (!rec || mode !== "recording") return;
    clearInterval(tick);
    mode = "saving";
    status = msg("ui.common.saving");
    try {
      const r = await rec.stop();
      rec = null;
      const stem = newStem();
      const ext = extFor(r.mime);
      const buf = await r.blob.arrayBuffer();
      await writeNoteAudio(date, stem, ext, toBase64(new Uint8Array(buf)));
      await writeNoteAudio(date, stem, "16k.wav", toBase64(await toWav16k(buf)));
      const a = await notesAddVoice(date, stem, `${stem}.${ext}`, Math.max(1, r.seconds));
      if (!a.ok) throw new Error(a.message);
      mode = "idle";
      await process();
    } catch (e) {
      error = msg("ui.notes.save_failed", { error: String(e) });
      mode = "idle";
      status = "";
    }
  }

  function cancel() {
    clearInterval(tick);
    rec?.cancel();
    rec = null;
    mode = "idle";
  }

  async function saveText() {
    if (!text.trim()) return;
    mode = "saving";
    error = "";
    try {
      const a = await notesAddText(date, text);
      if (!a.ok) throw new Error(a.message);
      text = "";
      mode = "idle";
      await process();
    } catch (e) {
      error = msg("ui.notes.save_failed", { error: String(e) });
      mode = "writing";
    }
  }

  let confirmDelete: string | null = $state(null);

  async function remove(n: Note) {
    if (confirmDelete !== n.note_id) {
      confirmDelete = n.note_id;
      return;
    }
    confirmDelete = null;
    await notesDelete(n.note_id);
    await refresh();
  }

  onMount(() => {
    refresh();
    return () => {
      cancel();
    };
  });
</script>

{#if !source || list.length || error}
<section class="commentary" aria-label={S("story.md.commentary")} data-testid="commentary">
  <div class="eyebrow">{S("story.md.commentary")}</div>
  {#if !list.length && !compact && !source}
    <p class="hint">{S("ui.notes.prompt")}</p>
  {/if}

  {#each list as n (n.note_id)}
    <article class="note" data-testid="note" data-state={n.state} data-kind={n.kind}>
      <header>
        <span class="note-time">{n.time}</span>
        <span class="kind">{n.kind === "voice" ? `${t("ui.notes.voice_note")}${n.duration_sec ? ` · ${mmss(n.duration_sec)}` : ""}` : t("ui.notes.text_note")}{n.source !== "windows" ? ` · ${t("ui.notes.from", { source: n.source })}` : ""}</span>
        {#if n.mood}<span class="mood mood-{n.mood}" data-testid="mood">{t(`ui.notes.mood.${n.mood}`)}</span>{/if}
        {#if !source}<button type="button" class="linkish del" onclick={() => remove(n)}>{confirmDelete === n.note_id ? t("ui.notes.delete_confirm") : t("ui.notes.delete")}</button>{/if}
      </header>
      {#if n.audio && listening[n.note_id]}
        <!-- the player below shows the transcript -->
      {:else if n.text}
        <blockquote>{n.text}</blockquote>
      {:else if n.state === "audio_deleted"}
        <p class="hint">{t("ui.notes.audio_deleted")}</p>
      {:else}
        {@const j = jobFor(`notes:${date}`)}
        {#if j}<p class="hint" role="status" data-testid="note-transcribing"><i class="spin" aria-hidden="true"></i> {t("ui.jobs.transcribing_inline")}{j.pct != null ? ` ${Math.round(j.pct)}%` : ""}</p>
        {:else}<p class="hint">{t("ui.notes.not_transcribed")}</p>{/if}
      {/if}
      {#if n.promises.length}<p class="promise"><b>{t("ui.notes.promised")}</b> {n.promises.join(" · ")}</p>{/if}
      {#if n.corrections.length}<p class="promise"><b>{t("ui.notes.for_the_record")}</b> {n.corrections.join(" · ")}</p>{/if}
      {#if n.audio}
        <TranscriptPlayer {date} note={n} {source} onopened={() => (listening[n.note_id] = true)} onerror={(e) => (error = e)} />
      {/if}
    </article>
  {/each}

  {#if source}
    <!-- read-only on the phone -->
  {:else if mode === "recording"}
    <div class="recbar" role="status">
      <span class="dot" aria-hidden="true"></span>
      {t("ui.notes.recording", { elapsed: mmss(elapsed), max: mmss(MAX_SECONDS) })}
      <button type="button" class="btn primary" onclick={stopRecording}>{t("ui.notes.stop_save")}</button>
      <button type="button" class="btn" onclick={cancel}>{t("ui.common.cancel")}</button>
    </div>
  {:else if mode === "writing"}
    <label for="note-text" class="sr-only">{t("ui.notes.your_note")}</label>
    <textarea id="note-text" rows="4" bind:value={text} maxlength="5000" placeholder={t("ui.notes.placeholder")}></textarea>
    <div class="row">
      <button type="button" class="btn primary" onclick={saveText} disabled={!text.trim()}>{t("ui.notes.save")}</button>
      <button type="button" class="btn" onclick={() => (mode = "idle")}>{t("ui.common.cancel")}</button>
    </div>
  {:else}
    <div class="row">
      <button type="button" class="btn primary" data-testid="record" onclick={record} disabled={mode === "saving"}>🎙 {t("ui.notes.record")}</button>
      <button type="button" class="btn" data-testid="write-note" onclick={() => (mode = "writing")} disabled={mode === "saving"}>✎ {t("ui.notes.write")}</button>
    </div>
    <p class="hint">{t("ui.notes.mic_hint")}</p>
  {/if}

  {#if needModel}
    <div class="notice" data-testid="need-model">
      <p>{t("ui.notes.need_model_1")}<b>{needModel.model_label}</b>{t("ui.notes.need_model_2")}<b>{needModel.download_mb} MB</b>{t("ui.notes.need_model_3")}</p>
      {#if download}
        <p role="status">{download.what || t("ui.notes.downloading")}: {download.pct}% ({t("ui.notes.of_mb", { done: download.done, total: download.total })})</p>
        <progress max="100" value={download.pct}></progress>
      {:else}
        <button type="button" class="btn primary" data-testid="download-model" onclick={getModel}>{t("ui.notes.download", { mb: needModel.download_mb })}</button>
      {/if}
    </div>
  {/if}
  {#if status}<p class="hint" role="status">{tm(status)}</p>{/if}
  {#if error}<p class="notice err" role="alert">{tm(error)}</p>{/if}
</section>
{/if}

<style>
  .spin { display: inline-block; width: 10px; height: 10px; border-radius: 50%; border: 2px solid var(--rail); border-right-color: transparent; animation: sp .8s linear infinite; vertical-align: -1px; }
  @keyframes sp { to { transform: rotate(360deg); } }
  .commentary { margin: 8px 0 32px; display: grid; gap: 12px; border-top: 1px solid var(--rule); padding-top: 20px; }
  .note { border: 1px solid var(--rule); border-radius: 6px; padding: 12px 14px; display: grid; gap: 6px; }
  .note header { display: flex; gap: 10px; align-items: center; flex-wrap: wrap; font-family: var(--mono); font-size: .72rem; color: var(--ink-2); }
  .note .note-time { color: var(--rail); font-weight: 600; }  /* not .when: that class draws the timeline dot */
  .note .del { margin-left: auto; font-family: var(--mono); font-size: .7rem; }
  .note blockquote { margin: 0; padding: 0 0 0 14px; border-left: 3px solid var(--rail); font-style: italic; font-size: 1.05rem; line-height: 1.5; overflow-wrap: anywhere; }
  .mood { border: 1px solid var(--rule); border-radius: 999px; padding: 1px 8px; }
  .mood-negative { color: var(--a-3); }
  .mood-positive { color: var(--a-5); }
  .promise { margin: 0; font-size: .9rem; }
  .recbar { display: flex; gap: 10px; align-items: center; flex-wrap: wrap; font-family: var(--mono); font-size: .8rem; }
  .recbar .dot { width: 12px; height: 12px; border-radius: 50%; background: var(--a-3); animation: pulse 1s infinite alternate; }
  @keyframes pulse { to { opacity: .3; } }
  textarea { font-family: var(--serif); font-size: 1rem; }
  progress { width: 100%; }
</style>
