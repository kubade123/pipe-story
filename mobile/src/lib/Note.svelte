<script lang="ts">
  import { onDestroy, untrack } from "svelte";
  import { defaultNoteDay, recordCancel, recordStart, recordStop, saveNote, type PhoneState } from "./phone";

  let { state: st, onstate, forDay = null }: { state: PhoneState; onstate?: (s: PhoneState) => void; forDay?: string | null } = $props();
  // from an episode: that episode's day; else the current story day (docs/NOTES_FORMAT.md §3)
  let day = $state(untrack(() => forDay) ?? defaultNoteDay()); // the parent re-creates this screen when forDay changes
  let text = $state("");
  let recording = $state(false);
  let seconds = $state(0);
  let recorded: number | null = $state(null);
  let msg = $state("");
  let ok = $state("");
  let timer: ReturnType<typeof setInterval> | undefined;

  async function start() {
    msg = ok = "";
    try {
      await recordStart();
      recording = true;
      recorded = null;
      seconds = 0;
      timer = setInterval(() => { seconds++; if (seconds >= 600) stop(); }, 1000);
    } catch (e) {
      msg = String(e).replace(/^Error: /, "");
    }
  }

  async function stop() {
    clearInterval(timer);
    recording = false;
    try {
      recorded = (await recordStop()).seconds;
    } catch (e) {
      msg = String(e).replace(/^Error: /, "");
    }
  }

  async function cancel() {
    clearInterval(timer);
    recording = false;
    recorded = null;
    await recordCancel().catch(() => {});
  }

  async function save(kind: "text" | "voice") {
    msg = ok = "";
    try {
      const r = await saveNote(kind, day, text);
      onstate?.(r.state);
      ok = st.paired ? "Saved. It goes to your PC with the next sync." : "Saved on the phone. It goes to your PC after pairing.";
      text = "";
      recorded = null;
    } catch (e) {
      msg = String(e).replace(/^Error: /, "");
    }
  }

  const mmss = (s: number) => `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
  onDestroy(() => { if (recording) cancel(); });
</script>

<section class="screen" data-screen="note" aria-label="Add a note">
  <h1>Your voice completes the story</h1>
  <p class="hint">A note is attached to its day and feeds the next episode. Your PC transcribes voice notes on the PC itself.</p>
  <label class="field" for="noteday">Which day is this about?</label>
  <input id="noteday" type="text" inputmode="numeric" bind:value={day} pattern="\d{4}-\d{2}-\d{2}" />

  <h2>Voice note</h2>
  <div class="card">
    {#if recording}
      <p role="status"><span class="recdot" aria-hidden="true"></span>Recording {mmss(seconds)} / 10:00</p>
      <div class="row">
        <button type="button" class="btn primary" onclick={stop}>Stop</button>
        <button type="button" class="btn" onclick={cancel}>Discard</button>
      </div>
    {:else if recorded !== null}
      <p>Recorded {mmss(recorded)}.</p>
      <div class="row">
        <button type="button" class="btn primary" onclick={() => save("voice")}>Save voice note</button>
        <button type="button" class="btn" onclick={cancel}>Discard</button>
      </div>
    {:else}
      <button type="button" class="btn primary" onclick={start}>● Record</button>
      <p class="hint">The microphone is on only while you record (up to 10 minutes).</p>
    {/if}
  </div>

  <h2>Text note</h2>
  <label class="field" for="notetext">What should the story know?</label>
  <textarea id="notetext" bind:value={text} placeholder="The 95 minutes was lunch with the team…"></textarea>
  <button type="button" class="btn primary block" disabled={!text.trim()} onclick={() => save("text")}>Save text note</button>
  {#if ok}<p class="ok" role="status">{ok}</p>{/if}
  {#if msg}<p class="err" role="alert">{msg}</p>{/if}
</section>
