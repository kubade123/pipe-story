<script lang="ts">
  import { onDestroy, onMount } from "svelte";
  import { companionEnable, companionPair, companionStatus, companionUnpair } from "../companion";
  import type { CompanionStatus, PairingOffer } from "../companion";
  import Reachability from "./Reachability.svelte";

  let st: CompanionStatus | null = $state(null);
  let offer: PairingOffer | null = $state(null);
  let busy = $state(false);
  let msg = $state("");
  let timer: ReturnType<typeof setInterval> | undefined;

  async function refresh() {
    try {
      st = await companionStatus();
    } catch (e) {
      msg = String(e);
    }
  }

  async function toggle(on: boolean) {
    busy = true;
    msg = "";
    try {
      st = await companionEnable(on);
      offer = null;
      if (on && st.running) offer = await companionPair();
    } catch (e) {
      msg = `Could not ${on ? "start" : "stop"} the phone companion: ${e}`;
      await refresh();
    } finally {
      busy = false;
    }
  }

  async function pair() {
    msg = "";
    try {
      offer = await companionPair();
    } catch (e) {
      msg = String(e);
    }
  }

  async function unpair(id: string, name: string | null) {
    if (!confirm(`Unpair ${name ?? id}? The phone stops syncing until you pair it again.`)) return;
    st = await companionUnpair(id);
  }

  const when = (s: string | null) => (s ? s.replace("T", " ").replace("Z", " UTC") : "never");

  onMount(() => {
    refresh();
    // a phone that pairs or syncs shows up without reopening Settings
    timer = setInterval(() => { if (st?.running) refresh(); }, 5000);
  });
  onDestroy(() => clearInterval(timer));
</script>

<fieldset class="group" aria-label="Phone companion">
  <legend>Phone companion</legend>
  <label class="check">
    <input type="checkbox" checked={st?.enabled ?? false} disabled={busy || !st} onchange={(e) => toggle(e.currentTarget.checked)} />
    Let the PipeStory app on my Android phone sync with this PC
  </label>
  <p class="hint">
    The phone reads your episodes, sends voice and text notes and its screen time (app names and times only) straight to this PC
    over your home Wi-Fi. Nothing goes through the internet. Off by default; while it is on, PipeStory listens on your local
    network only, and Windows lets phones in on networks marked Private (the installer adds that firewall rule).
  </p>
  {#if st?.error}<p class="notice err" role="alert">{st.error}</p>{/if}
  {#if msg}<p class="notice err" role="alert">{msg}</p>{/if}

  {#if st?.running}
    {#if offer}
      <div class="pairing">
        {#if offer.svg}<div class="qr" aria-label="Pairing QR code">{@html offer.svg}</div>{/if}
        <div>
          <p><b>On the phone:</b> open PipeStory, tap <i>Scan the QR code</i> and point it here.</p>
          <p class="hint">Can't scan? Tap <i>Enter code</i> on the phone and type or paste:</p>
          <code class="paircode">{offer.payload}</code>
          <p class="hint">The code works once and expires in {Math.round(offer.expires_in_sec / 60)} minutes.</p>
        </div>
      </div>
    {:else}
      <button type="button" class="btn" onclick={pair}>Pair a phone</button>
    {/if}
    <Reachability live={offer !== null} />
    {#if st.fingerprint}<p class="hint">Certificate fingerprint: <code class="fp">{st.fingerprint.match(/.{1,4}/g)?.join(" ")}</code></p>{/if}
  {/if}

  {#if st && st.devices.length}
    <h3 class="sub">Paired phones</h3>
    <ul class="devices">
      {#each st.devices as d (d.device_id)}
        <li>
          <b>{d.name ?? d.device_id}</b>
          <span class="hint">last sync {when(d.last_upload_utc)} · {d.events_received ?? 0} app sessions · {d.notes_received ?? 0} notes</span>
          <button type="button" class="btn" onclick={() => unpair(d.device_id, d.name)}>Unpair</button>
        </li>
      {/each}
    </ul>
  {/if}
</fieldset>

<style>
  .pairing { display: flex; flex-wrap: wrap; gap: 16px; align-items: flex-start; margin: 8px 0; }
  .qr { background: #fff; padding: 8px; border-radius: 8px; width: 240px; max-width: 100%; }
  .qr :global(svg) { width: 100%; height: auto; display: block; }
  .pairing > div:last-child { flex: 1 1 240px; min-width: 0; }
  .paircode, .fp { display: block; overflow-wrap: anywhere; font-size: 0.8rem; user-select: all; }
  .devices { list-style: none; padding: 0; margin: 4px 0; display: grid; gap: 8px; }
  .devices li { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; }
  .sub { font-size: 1rem; margin: 12px 0 4px; }
  .check { display: flex; gap: 8px; align-items: center; }
</style>
