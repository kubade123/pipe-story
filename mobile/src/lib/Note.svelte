<script lang="ts">
  import { onDestroy, untrack } from "svelte";
  import { defaultNoteDay, errText, recordCancel, recordStart, recordStop, saveNote, type PhoneState } from "./phone";
  import { type Msg, msg, t, tm } from "$shared/i18n.svelte";

  let { state: st, onstate, forDay = null }: { state: PhoneState; onstate?: (s: PhoneState) => void; forDay?: string | null } = $props();
  // from an episode: that episode's day; else the current story day (docs/NOTES_FORMAT.md §3)
  let day = $state(untrack(() => forDay) ?? defaultNoteDay()); // the parent re-creates this screen when forDay changes
  let text = $state("");
  let recording = $state(false);
  let seconds = $state(0);
  let recorded: number | null = $state(null);
  let note = $state("");
  let ok: Msg | string = $state("");
  let timer: ReturnType<typeof setInterval> | undefined;

  async function start() {
    note = ok = "";
    try {
      await recordStart();
      recording = true;
      recorded = null;
      seconds = 0;
      timer = setInterval(() => { seconds++; if (seconds >= 600) stop(); }, 1000);
    } catch (e) {
      note = errText(e);
    }
  }

  async function stop() {
    clearInterval(timer);
    recording = false;
    try {
      recorded = (await recordStop()).seconds;
    } catch (e) {
      note = errText(e);
    }
  }

  async function cancel() {
    clearInterval(timer);
    recording = false;
    recorded = null;
    await recordCancel().catch(() => {});
  }

  async function save(kind: "text" | "voice") {
    note = ok = "";
    try {
      const r = await saveNote(kind, day, text);
      onstate?.(r.state);
      ok = st.paired ? msg("phone.note.saved_sync") : msg("phone.note.saved_local");
      text = "";
      recorded = null;
    } catch (e) {
      note = errText(e);
    }
  }

  const mmss = (s: number) => `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
  onDestroy(() => { if (recording) cancel(); });
</script>

<section class="screen" data-screen="note" aria-label={t("phone.note.aria")}>
  <h1>{t("phone.note.title")}</h1>
  <p class="hint">{t("phone.note.hint")}</p>
  <label class="field" for="noteday">{t("phone.note.day")}</label>
  <input id="noteday" type="text" inputmode="numeric" bind:value={day} pattern="\d{4}-\d{2}-\d{2}" />

  <h2>{t("phone.note.voice")}</h2>
  <div class="card">
    {#if recording}
      <p role="status"><span class="recdot" aria-hidden="true"></span>{t("ui.notes.recording", { elapsed: mmss(seconds), max: "10:00" })}</p>
      <div class="row">
        <button type="button" class="btn primary" onclick={stop}>{t("ui.health.stop")}</button>
        <button type="button" class="btn" onclick={cancel}>{t("phone.note.discard")}</button>
      </div>
    {:else if recorded !== null}
      <p>{t("phone.note.recorded", { time: mmss(recorded) })}</p>
      <div class="row">
        <button type="button" class="btn primary" onclick={() => save("voice")}>{t("phone.note.save_voice")}</button>
        <button type="button" class="btn" onclick={cancel}>{t("phone.note.discard")}</button>
      </div>
    {:else}
      <button type="button" class="btn primary" data-action="record" onclick={start}>● {t("phone.note.record")}</button>
      <p class="hint">{t("phone.note.mic_hint")}</p>
    {/if}
  </div>

  <h2>{t("phone.note.text")}</h2>
  <label class="field" for="notetext">{t("phone.note.text_label")}</label>
  <textarea id="notetext" bind:value={text} placeholder={t("phone.note.text_ph")}></textarea>
  <button type="button" class="btn primary block" data-action="save-text" disabled={!text.trim()} onclick={() => save("text")}>{t("phone.note.save_text")}</button>
  {#if ok}<p class="ok" role="status">{tm(ok)}</p>{/if}
  {#if note}<p class="err" role="alert">{note}</p>{/if}
</section>
