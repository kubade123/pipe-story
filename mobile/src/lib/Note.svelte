<script lang="ts">
  import { onMount, untrack } from "svelte";
  import { dayBefore, defaultNoteDay, errText, localDate, openAppSettings, pendingNotes, recordCancel, recordStart, recordStop, retryNote, saveNote, validDay, type PendingNote, type PhoneState } from "./phone";
  import { applyRec, mmss, pollRec, rec } from "./rec.svelte";
  import { type Msg, msg, t, tm } from "$shared/i18n.svelte";

  let { state: st, onstate, forDay = null, auto = null }: { state: PhoneState; onstate?: (s: PhoneState) => void; forDay?: string | null; auto?: "record" | "text" | null } = $props();
  // from an episode: that episode's day; else the current story day (docs/NOTES_FORMAT.md §3), by the PC's day start
  const today = () => defaultNoteDay(new Date(), st.day_start);
  let day = $state(untrack(() => forDay) ?? untrack(today)); // the parent re-creates this screen when forDay changes
  // the owner picked a day: it stays; else the default follows the clock (the screen left open past the day start)
  let picked = untrack(() => forDay !== null);
  let text = $state("");
  let recorded: { seconds: number; id: string } | null = $state(null);
  let pending: PendingNote[] = $state([]);
  const refresh = () => pendingNotes().then((l) => (pending = l)).catch(() => {});
  $effect(() => { void st.queued_notes; void st.failed_notes; refresh(); });
  let note = $state("");
  let noMic = $state(false);
  let ok: Msg | string = $state("");
  const seconds = $derived(Math.floor(rec.elapsedMs / 1000));
  const maxDay = $derived(localDate(new Date()));

  function setDay(d: string) {
    day = d;
    picked = true;
  }

  async function start() {
    note = ok = "";
    noMic = false;
    if (!validDay(day)) { note = errText("i18n:phone.err.pick_day"); return; }
    try {
      applyRec(await recordStart(day));
      recorded = null;
    } catch (e) {
      noMic = /phone\.err\.no_mic/.test(String(e));
      note = errText(e);
    }
  }

  async function stop() {
    note = "";
    try {
      // saved on the phone right now; the PC is not needed
      const r = await recordStop(validDay(day) ? day : today());
      recorded = { seconds: r.seconds, id: r.note_id };
      onstate?.(r.state);
      refresh();
    } catch (e) {
      note = errText(e);
    }
    await pollRec();
  }

  async function cancel() {
    const id = recorded?.id;
    recorded = null;
    const r = await recordCancel(rec.recording ? undefined : id).catch(() => null);
    if (r?.state) onstate?.(r.state);
    await pollRec();
    refresh();
  }

  async function drop(id: string) {
    const r = await recordCancel(id).catch(() => null);
    if (r?.state) onstate?.(r.state);
    refresh();
  }

  async function retry(id: string) {
    const r = await retryNote(id).catch(() => null);
    if (r?.state) onstate?.(r.state);
    refresh();
  }

  // the notification's Stop or the 10-minute limit saved the note while this screen was away
  $effect(() => {
    const s = rec.saved;
    if (!s) return;
    untrack(() => {
      recorded = { seconds: s.seconds, id: s.note_id };
      rec.saved = null;
      refresh();
    });
  });

  async function save() {
    note = ok = "";
    if (!validDay(day)) { note = errText("i18n:phone.err.pick_day"); return; }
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
    void pollRec().then(() => { if (auto === "record" && !rec.recording) void start(); });
    if (auto === "text") document.getElementById("notetext")?.focus();
    // back after a while (the day may have turned at the day start): a day nobody picked follows the clock
    const onVis = () => { if (document.visibilityState === "visible" && !picked) day = today(); };
    document.addEventListener("visibilitychange", onVis);
    return () => document.removeEventListener("visibilitychange", onVis);
  });
  // leaving this screen never stops or discards the recording: it goes on in the phone's service,
  // and the tab bar shows a "recording" pill that leads back here (B1)
</script>

<section class="screen" data-screen="note" aria-label={t("phone.note.aria")}>
  <h1>{t("phone.note.title")}</h1>
  <p class="hint">{t("phone.note.hint")}</p>
  <label class="field" for="noteday">{t("phone.note.day")}</label>
  <div class="dayrow">
    <input id="noteday" type="date" max={maxDay} value={day} oninput={(e) => setDay((e.target as HTMLInputElement).value)} />
    <button type="button" class="btn small chip" aria-pressed={day === today()} onclick={() => setDay(today())}>{t("phone.note.today")}</button>
    <button type="button" class="btn small chip" aria-pressed={day === dayBefore(today())} onclick={() => setDay(dayBefore(today()))}>{t("phone.note.yesterday")}</button>
  </div>

  <h2>{t("phone.note.voice")}</h2>
  <div class="card">
    {#if rec.recording}
      <p role="status" data-testid="recording"><span class="recdot" aria-hidden="true"></span>{t("ui.notes.recording", { elapsed: mmss(seconds), max: mmss(rec.maxMs / 1000) })}</p>
      <p class="hint">{t("phone.note.rec_keeps")}</p>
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
      {#if noMic}
        <!-- B9: Android asks no more after "Don't allow": the way is the app's settings -->
        <p class="err" role="alert">{note}</p>
        <p class="hint">{t("phone.note.mic_settings_hint")}</p>
        <button type="button" class="btn" data-action="app-settings" onclick={() => openAppSettings().catch(() => null)}>{t("phone.note.app_settings")}</button>
      {/if}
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
        <li class:failed={n.failed} data-testid={n.failed ? "failed-note" : undefined}><strong>{n.story_date}</strong> · {n.kind === "voice" ? `${t("phone.note.voice")} ${mmss(n.duration_sec)}` : n.kind === "photo" ? `${t("phone.qol.picture")}${n.text ? `: ${n.text}` : ""}` : n.text}<br />
          {#if n.failed}
            <span class="err">{t("phone.note.failed")}</span> <span class="hint">· {t("phone.note.failed_hint")}</span>
            <span class="row acts">
              <button type="button" class="btn small" onclick={() => retry(n.note_id)}>{t("phone.note.retry")}</button>
              <button type="button" class="btn small danger" onclick={() => drop(n.note_id)}>{t("phone.note.delete")}</button>
            </span>
          {:else}
            <span class="hint">{t("phone.note.waiting")}</span>
          {/if}
        </li>
      {/each}
    </ul>
  {/if}
  {#if ok}<p class="ok" role="status" data-testid="note-saved">{tm(ok)}</p>{/if}
  {#if note && !noMic}<p class="err" role="alert">{note}</p>{/if}
</section>

<style>
  .dayrow { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; }
  .dayrow input { flex: 1 1 160px; min-width: 0; min-height: 44px; font-size: 16px; padding: 8px 12px; border-radius: 10px; }
  .chip { min-height: 44px; }
  .chip[aria-pressed="true"] { background: var(--accent-soft); border-color: var(--accent); color: var(--ink); font-weight: 600; }
  .acts { display: flex; gap: 8px; margin-top: 6px; }
</style>
