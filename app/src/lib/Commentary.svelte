<script lang="ts">
  // Director's commentary (M4, PRD §3.1/§5.4): the person's own voice or text
  // notes for one story day, and the recorder. A voice note is saved as
  // Opus/WebM plus a 16 kHz WAV for local transcription (whisper.cpp), then the
  // pipeline writes the scrubbed transcript, mood, promises and corrections.
  import { onMount } from "svelte";
  import {
    notesAddText, notesAddVoice, notesDelete, notesList, notesProcess, readNoteAudio, voiceSetup, voiceStatus, writeNoteAudio,
  } from "./api";
  import { extFor, fromBase64, MAX_SECONDS, mmss, newStem, startRecording, toBase64, toWav16k, type Recorder } from "./audio";
  import type { Note, VoiceStatus } from "./types";

  let { date, compact = false }: { date: string; compact?: boolean } = $props();

  let list: Note[] = $state([]);
  let mode: "idle" | "recording" | "writing" | "saving" = $state("idle");
  let text = $state("");
  let rec: Recorder | null = null;
  let elapsed = $state(0);
  let tick: ReturnType<typeof setInterval> | undefined;
  let status = $state("");
  let error = $state("");
  let needModel: VoiceStatus | null = $state(null);
  let download: { what: string; pct: number; done: number; total: number } | null = $state(null);
  let players: Record<string, string> = $state({});
  let converting = new Set<string>();

  const MOOD: Record<string, string> = { positive: "upbeat", negative: "low", mixed: "mixed", neutral: "calm" };

  async function refresh() {
    try {
      list = (await notesList(date)).notes;
      error = "";
    } catch (e) {
      error = String(e);
    }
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
          error = `Could not prepare a note for transcription: ${e}`;
        }
      }
      await process();
    }
  }

  async function process() {
    status = "Listening to your note…";
    try {
      const r = await notesProcess(date, (e) => { if (e.what === "transcribing") status = "Transcribing on this PC (low priority)…"; });
      if (r.needs_model) {
        needModel = await voiceStatus();
        status = "";
      } else {
        needModel = null;
        status = r.errors.length ? "" : r.transcribed ? "Transcribed." : "";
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
      if (!st.ready) throw new Error(st.message || "the speech model is not ready");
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
      error = `The microphone is not available: ${e instanceof Error ? e.message : e}. Check Windows Settings > Privacy & security > Microphone.`;
      mode = "idle";
    }
  }

  async function stopRecording() {
    if (!rec || mode !== "recording") return;
    clearInterval(tick);
    mode = "saving";
    status = "Saving…";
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
      error = `Could not save the note: ${e}`;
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
      error = `Could not save the note: ${e}`;
      mode = "writing";
    }
  }

  async function play(n: Note) {
    try {
      const a = await readNoteAudio(date, n.audio!);
      players[n.note_id] = URL.createObjectURL(new Blob([fromBase64(a.data) as BlobPart], { type: a.mime }));
    } catch (e) {
      error = String(e);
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
    if (players[n.note_id]) URL.revokeObjectURL(players[n.note_id]);
    await refresh();
  }

  onMount(() => {
    refresh();
    return () => {
      cancel();
      Object.values(players).forEach((u) => URL.revokeObjectURL(u));
    };
  });
</script>

<section class="commentary" aria-label="Director's commentary" data-testid="commentary">
  <div class="eyebrow">Director's commentary</div>
  {#if !list.length && !compact}
    <p class="hint">Your own words make the story true. What happened off screen? How did it feel? Anything to promise for tomorrow?</p>
  {/if}

  {#each list as n (n.note_id)}
    <article class="note" data-testid="note" data-state={n.state} data-kind={n.kind}>
      <header>
        <span class="note-time">{n.time}</span>
        <span class="kind">{n.kind === "voice" ? `voice note${n.duration_sec ? ` · ${mmss(n.duration_sec)}` : ""}` : "text note"}{n.source !== "windows" ? ` · from ${n.source}` : ""}</span>
        {#if n.mood}<span class="mood mood-{n.mood}" data-testid="mood">{MOOD[n.mood] ?? n.mood}</span>{/if}
        <button type="button" class="linkish del" onclick={() => remove(n)}>{confirmDelete === n.note_id ? "Delete for good?" : "Delete"}</button>
      </header>
      {#if n.text}
        <blockquote>{n.text}</blockquote>
      {:else if n.state === "audio_deleted"}
        <p class="hint">The recording was deleted after the retention period.</p>
      {:else}
        <p class="hint">Not transcribed yet.</p>
      {/if}
      {#if n.promises.length}<p class="promise"><b>Promised:</b> {n.promises.join(" · ")}</p>{/if}
      {#if n.corrections.length}<p class="promise"><b>For the record:</b> {n.corrections.join(" · ")}</p>{/if}
      {#if n.audio}
        {#if players[n.note_id]}
          <audio controls src={players[n.note_id]}></audio>
        {:else}
          <button type="button" class="btn" onclick={() => play(n)}>▶ Play</button>
        {/if}
      {/if}
    </article>
  {/each}

  {#if mode === "recording"}
    <div class="recbar" role="status">
      <span class="dot" aria-hidden="true"></span>
      Recording {mmss(elapsed)} / {mmss(MAX_SECONDS)}
      <button type="button" class="btn primary" onclick={stopRecording}>Stop and save</button>
      <button type="button" class="btn" onclick={cancel}>Cancel</button>
    </div>
  {:else if mode === "writing"}
    <label for="note-text" class="sr-only">Your note</label>
    <textarea id="note-text" rows="4" bind:value={text} maxlength="5000" placeholder="What happened today, in your words…"></textarea>
    <div class="row">
      <button type="button" class="btn primary" onclick={saveText} disabled={!text.trim()}>Save note</button>
      <button type="button" class="btn" onclick={() => (mode = "idle")}>Cancel</button>
    </div>
  {:else}
    <div class="row">
      <button type="button" class="btn primary" onclick={record} disabled={mode === "saving"}>🎙 Record a voice note</button>
      <button type="button" class="btn" onclick={() => (mode = "writing")} disabled={mode === "saving"}>✎ Write a note</button>
    </div>
    <p class="hint">Up to 10 minutes. The microphone is on only while you record; the recording stays on this PC and is transcribed here.</p>
  {/if}

  {#if needModel}
    <div class="notice" data-testid="need-model">
      <p>To turn your voice into text, PipeStory needs its speech model once: <b>{needModel.model_label}</b>, about <b>{needModel.download_mb} MB</b> (change it in Settings → Voice notes). It is downloaded, checked and kept on this PC.</p>
      {#if download}
        <p role="status">{download.what || "Downloading"}: {download.pct}% ({download.done} of {download.total} MB)</p>
        <progress max="100" value={download.pct}></progress>
      {:else}
        <button type="button" class="btn primary" onclick={getModel}>Download the speech model ({needModel.download_mb} MB)</button>
      {/if}
    </div>
  {/if}
  {#if status}<p class="hint" role="status">{status}</p>{/if}
  {#if error}<p class="notice err" role="alert">{error}</p>{/if}
</section>

<style>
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
  audio { width: 100%; }
  .recbar { display: flex; gap: 10px; align-items: center; flex-wrap: wrap; font-family: var(--mono); font-size: .8rem; }
  .recbar .dot { width: 12px; height: 12px; border-radius: 50%; background: var(--a-3); animation: pulse 1s infinite alternate; }
  @keyframes pulse { to { opacity: .3; } }
  textarea { font-family: var(--serif); font-size: 1rem; }
  progress { width: 100%; }
</style>
