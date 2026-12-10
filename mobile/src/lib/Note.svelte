<script lang="ts">
  import { onDestroy, onMount, untrack } from "svelte";
  import { defaultNoteDay, errText, pendingNotes, recordCancel, recordStart, recordStop, saveNote, type PendingNote, type PhoneState } from "./phone";
  import { type Msg, msg, t, tm } from "$shared/i18n.svelte";

  let { state: st, onstate, forDay = null, auto = null }: { state: PhoneState; onstate?: (s: PhoneState) => void; forDay?: string | null; auto?: "record" | "text" | null } = $props();
  // from an episode: that episode's day; else the current story day (docs/NOTES_FORMAT.md §3)
  let day = $state(untrack(() => forDay) ?? defaultNoteDay()); // the parent re-creates this screen when forDay changes
  let text = $state("");
  let recording = $state(false);
  let seconds = $state(0);
  let recorded: { seconds: number; id: string } | null = $state(null);
  let pending: PendingNote[] = $state([]);
  const refresh = () => pendingNotes().then((l) => (pending = l)).catch(() => {});
  $effect(() => { void st.queued_notes; refresh(); });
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
      // saved on the phone right now; the PC is not needed
      const r = await recordStop(day);
      recorded = { seconds: r.seconds, id: r.note_id };
      onstate?.(r.state);
      refresh();
    } catch (e) {
      note = errText(e);
    }
  }

  async function cancel() {
    clearInterval(timer);
    const id = recorded?.id;
    recording = false;
    recorded = null;
    const r = await recordCancel(id).catch(() => null);
    if (r?.state) onstate?.(r.state);
    refresh();
  }

  async function save() {
    note = ok = "";
    try {
      const r = await saveNote(day, text);
      onstate?.(r.state);
      ok = msg("phone.note.waiting");
      text = "";
      refresh();
    } catch (e) {
      note = errText(e);
    }
  }

  // the home-screen widget: straight into recording, or into the text box
  onMount(() => {
    if (auto === "record" && !st.recording) void start();
    else if (auto === "text") document.getElementById("notetext")?.focus();
  });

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
      <p role="status" data-testid="saved-voice">{t("phone.note.recorded", { time: mmss(recorded.seconds) })} {t("phone.note.waiting")}</p>
      <div class="row">
        <button type="button" class="btn primary" onclick={() => (recorded = null)}>{t("phone.note.again")}</button>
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
  <button type="button" class="btn primary block" data-action="save-text" disabled={!text.trim()} onclick={save}>{t("phone.note.save_text")}</button>
  {#if pending.length}
    <h2>{t("phone.note.pending", { count: pending.length })}</h2>
    <ul class="card pending" data-testid="pending">
      {#each pending as n (n.note_id)}
        <li><strong>{n.story_date}</strong> · {n.kind === "voice" ? `${t("phone.note.voice")} ${mmss(n.duration_sec)}` : n.kind === "photo" ? `${t("phone.qol.picture")}${n.text ? `: ${n.text}` : ""}` : n.text}<br /><span class="hint">{t("phone.note.waiting")}</span></li>
      {/each}
    </ul>
  {/if}
  {#if ok}<p class="ok" role="status" data-testid="note-saved">{tm(ok)}</p>{/if}
  {#if note}<p class="err" role="alert">{note}</p>{/if}
</section>
