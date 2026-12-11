<script lang="ts">
  // A voice note you can read while it plays: the transcript in paragraphs (each with a
  // time you can click), the word being spoken highlighted, click any word to jump there.
  // Audio and words stay on this PC (read from the media folder through the app).
  import { onDestroy } from "svelte";
  import { notesRetime, notesTranscript, readNoteAudio, writeNoteAudio } from "./api";
  import { fromBase64, mmss, toBase64, toWav16k } from "./audio";
  import { t } from "./i18n.svelte";
  import { jobFor } from "./jobsStore.svelte";
  import { activeWord, paragraphsOf, seekTime } from "./transcript";
  import type { Note, NoteTranscript, NotesSource } from "./types";

  let { date, note, onerror = () => {}, onopened = () => {}, source }: { date: string; note: Note; onerror?: (e: string) => void; onopened?: () => void; source?: NotesSource } = $props();
  let opened = $state(false);

  let src = $state("");
  let tr: NoteTranscript | null = $state(null);
  let busy = $state("");
  let audio: HTMLAudioElement | undefined = $state();
  let box: HTMLElement | undefined = $state();
  let cur = $state(-1);
  let focusIdx = $state(0);
  let playing = $state(false);
  let raf = 0;
  // Auto-follow of the spoken word pauses when the reader scrolls by hand; "Back to current" resumes it.
  let following = $state(true);
  let big = $state(false);
  let autoScrollUntil = 0; // our own scrolling must not count as the reader's
  const job = $derived(jobFor(`note:${note.note_id}`));

  async function load() {
    busy = "load";
    try {
      const a: { mime: string; data?: string; url?: string } = source ? await source.audio(date, note.audio!) : await readNoteAudio(date, note.audio!);
      src = a.url ?? URL.createObjectURL(new Blob([fromBase64(a.data ?? "") as BlobPart], { type: a.mime }));
      tr = note.timed ? await loadWords() : null;
      opened = true;
      onopened();
    } catch (e) {
      onerror(String(e));
    } finally {
      busy = "";
    }
  }

  // the phone streams the audio from a file URL; if the web view cannot play that, fetch it once as base64
  let triedInline = false;
  async function audioFailed() {
    if (triedInline || !source || src.startsWith("blob:") || !note.audio) return;
    triedInline = true;
    try {
      const a = await source.audio(date, note.audio, true);
      if (a.data) src = URL.createObjectURL(new Blob([fromBase64(a.data) as BlobPart], { type: a.mime }));
    } catch { /* the error row below stays */ }
  }

  /** The timed words: this PC's pipeline, or (phone) the PC through the sync service. */
  async function loadWords(): Promise<NoteTranscript | null> {
    if (source) {
      const w = await source.words(date, note.stem ?? "").catch(() => null);
      return w && w.words.length ? { note_id: note.note_id, words: w.words, paragraphs: paragraphsOf(w.words), text: "", language: w.language, duration_sec: note.duration_sec } : null;
    }
    const v = await notesTranscript(note.note_id);
    return v.words.length ? v : null;
  }

  /** Older notes have text but no word timing: transcribe the audio once more here, on this PC. */
  async function sync() {
    busy = "sync";
    try {
      const a = await readNoteAudio(date, note.audio!);
      const wav = await toWav16k(fromBase64(a.data).buffer as ArrayBuffer);
      await writeNoteAudio(date, note.audio!.split(".")[0], "16k.wav", toBase64(wav));
      const r = await notesRetime(date, note.note_id, () => {});
      if (r.errors.length) throw new Error(r.errors[0]);
      const v = await notesTranscript(note.note_id);
      tr = v.words.length ? v : null;
    } catch (e) {
      onerror(t("ui.notes.synced_failed", { error: String(e) }));
    } finally {
      busy = "";
    }
  }

  function update() {
    if (audio && tr) {
      const i = activeWord(tr.words, audio.currentTime);
      if (i !== cur) {
        cur = i;
        if (i >= 0 && playing) follow(i);
      }
    }
    raf = playing ? requestAnimationFrame(update) : 0;
  }
  function onplay() {
    playing = true;
    if (!raf) raf = requestAnimationFrame(update);
  }
  function onpause() {
    playing = false;
    update(); // settle the highlight at the paused position
  }

  /** Keep the spoken word in view, but never fight a reader who scrolled away. */
  function follow(i: number) {
    const el = box?.querySelector<HTMLElement>(`[data-i="${i}"]`);
    if (!el || !box || !following) return;
    const b = box.getBoundingClientRect();
    const r = el.getBoundingClientRect();
    if (r.top < b.top + 4 || r.bottom > b.bottom - 4) {
      autoScrollUntil = Date.now() + 900;
      el.scrollIntoView({ block: "center", behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" });
    }
  }

  /** The reader scrolled (wheel, touch, scrollbar, keys): stop following. Our own smooth scroll is ignored. */
  function userScrolled() {
    if (Date.now() < autoScrollUntil) return;
    following = false;
  }
  function backToCurrent() {
    following = true;
    if (cur >= 0) follow(cur);
  }

  function seek(sec: number) {
    if (!audio) return;
    following = true;
    audio.currentTime = sec;
    update();
    audio.play().catch(() => {});
  }

  function keys(e: KeyboardEvent) {
    if (!tr) return;
    const n = tr.words.length;
    const step = e.key === "ArrowRight" || e.key === "ArrowDown" ? 1 : e.key === "ArrowLeft" || e.key === "ArrowUp" ? -1 : 0;
    const to = e.key === "Home" ? 0 : e.key === "End" ? n - 1 : step ? Math.min(n - 1, Math.max(0, focusIdx + step)) : -1;
    if (to < 0) return;
    e.preventDefault();
    focusIdx = to;
    box?.querySelector<HTMLElement>(`[data-i="${to}"]`)?.focus();
  }

  function rate(e: Event) {
    if (audio) audio.playbackRate = Number((e.currentTarget as HTMLSelectElement).value);
  }

  onDestroy(() => {
    if (raf) cancelAnimationFrame(raf);
    if (src.startsWith("blob:")) URL.revokeObjectURL(src);
  });
</script>

<div class="tp" data-testid="transcript-player">
  {#if !opened}
    <button type="button" class="btn" data-testid="tp-open" onclick={load} disabled={busy === "load"}>▶ {t("ui.notes.listen")}</button>
  {:else}
    <div class="bar">
      <audio bind:this={audio} controls {src} onerror={audioFailed} onplay={onplay} onpause={onpause} onended={onpause} onseeked={update} ontimeupdate={() => !playing && update()}></audio>
      {#if tr}
        <label class="speed">{t("ui.notes.speed")}
          <select onchange={rate}><option value="1">1×</option><option value="1.25">1.25×</option><option value="1.5">1.5×</option><option value="2">2×</option></select>
        </label>
      {/if}
    </div>
    {#if tr}
      {@const words = tr.words}
      <div class="wrap" class:big>
      <!-- svelte-ignore a11y_no_noninteractive_element_interactions -->
      <div class="words" bind:this={box} onwheel={userScrolled} ontouchmove={userScrolled} onpointerdown={(e) => { if (e.target === box) userScrolled(); }} role="group" aria-label={t("ui.notes.transcript")} lang={tr.language ?? undefined} onkeydown={keys} data-testid="tp-words">
        {#each tr.paragraphs as p (p.first)}
          <div class="para">
            <button type="button" class="ts" data-testid="tp-time" aria-label={t("ui.notes.seek_to", { time: mmss(p.start) })} onclick={() => seek(p.start)}>{mmss(p.start)}</button>
            <p>
              {#each words.slice(p.first, p.last + 1) as w, k (p.first + k)}
                {@const i = p.first + k}
                <button type="button" class="w" class:on={i === cur} data-i={i} tabindex={i === focusIdx ? 0 : -1} aria-current={i === cur ? "true" : undefined}
                  onfocus={() => (focusIdx = i)} onclick={() => seek(seekTime(w))}>{w.w}</button>{" "}
              {/each}
            </p>
          </div>
        {/each}
      </div>
        {#if !following && cur >= 0}
          <button type="button" class="btn back" data-testid="tp-back" onclick={backToCurrent}>↓ {t("ui.notes.back_to_current")}</button>
        {/if}
        <button type="button" class="linkish size" data-testid="tp-expand" aria-pressed={big} onclick={() => (big = !big)}>{big ? t("ui.notes.collapse") : t("ui.notes.expand")}</button>
      </div>
    {:else if note.text}
      <blockquote>{note.text}</blockquote>
      {#if note.state !== "audio_deleted" && !source}
        <p class="hint">{busy === "sync" ? `${t("ui.notes.syncing")}${job?.pct != null ? ` ${Math.round(job.pct)}%` : ""}` : t("ui.notes.sync_hint")}</p>
        <button type="button" class="btn" data-testid="tp-sync" onclick={sync} disabled={busy === "sync"}>{t("ui.notes.sync_words")}</button>
      {/if}
    {/if}
  {/if}
</div>

<style>
  .tp { display: grid; gap: 8px; }
  .bar { display: flex; gap: 10px; align-items: center; flex-wrap: wrap; }
  audio { flex: 1 1 240px; min-width: 0; }
  .speed { font-family: var(--mono); font-size: .72rem; color: var(--ink-2); display: flex; gap: 6px; align-items: center; }
  .wrap { position: relative; display: grid; gap: 4px; }
  .wrap .words { align-content: start; max-height: 70vh; }
  .wrap.big .words { max-height: none; height: calc(100vh - 200px); }
  .size { justify-self: end; font-size: .72rem; background: none; border: 0; color: var(--ink-2); cursor: pointer; text-decoration: underline; }
  .back { position: absolute; right: 18px; bottom: 34px; box-shadow: 0 4px 14px rgba(0,0,0,.3); }
  .words { max-height: none; overflow-y: auto; display: grid; gap: 10px; padding: 8px 10px; border-left: 3px solid var(--rail); scroll-behavior: auto; }
  .para { display: grid; grid-template-columns: 3.2rem 1fr; gap: 8px; align-items: baseline; }
  .para p { margin: 0; font-family: var(--serif); font-size: 1.05rem; line-height: 1.65; overflow-wrap: anywhere; }
  .ts { font-family: var(--mono); font-size: .72rem; color: var(--rail); background: none; border: 0; padding: 2px 0; cursor: pointer; text-align: left; text-decoration: underline dotted; }
  .w { font: inherit; color: inherit; background: none; border: 0; padding: 0 1px; margin: 0; cursor: pointer; border-radius: 3px; }
  .w:hover { background: color-mix(in srgb, var(--rail) 18%, transparent); }
  .w.on { background: var(--rail); color: var(--accent-ink); }
  .w:focus-visible, .ts:focus-visible { outline: 2px solid var(--rail); outline-offset: 1px; }
  blockquote { margin: 0; padding: 0 0 0 14px; border-left: 3px solid var(--rail); font-style: italic; line-height: 1.5; overflow-wrap: anywhere; }
  @media (prefers-reduced-motion: reduce) { .w { transition: none; } }
</style>
