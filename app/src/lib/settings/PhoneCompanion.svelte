<script lang="ts">
  import { onDestroy, onMount } from "svelte";
  import { companionEnable, companionPair, companionStatus, companionUnpair } from "../companion";
  import type { CompanionStatus, PairingOffer } from "../companion";
  import Reachability from "./Reachability.svelte";
  import { fmtDateTime, msg, t, tm, type Msg } from "../i18n.svelte";

  let st: CompanionStatus | null = $state(null);
  let offer: PairingOffer | null = $state(null);
  let busy = $state(false);
  let note: Msg | string = $state("");
  let timer: ReturnType<typeof setInterval> | undefined;

  async function refresh() {
    try {
      st = await companionStatus();
    } catch (e) {
      note = String(e);
    }
  }

  async function toggle(on: boolean) {
    busy = true;
    note = "";
    try {
      st = await companionEnable(on);
      offer = null;
      if (on && st.running) offer = await companionPair();
    } catch (e) {
      note = msg(on ? "ui.phone.start_failed" : "ui.phone.stop_failed", { error: String(e) });
      await refresh();
    } finally {
      busy = false;
    }
  }

  async function pair() {
    note = "";
    try {
      offer = await companionPair();
    } catch (e) {
      note = String(e);
    }
  }

  async function unpair(id: string, name: string | null) {
    if (!confirm(t("ui.phone.unpair_confirm", { name: name ?? id }))) return;
    st = await companionUnpair(id);
  }

  const when = (s: string | null) => (s ? fmtDateTime(s) : t("ui.common.never"));

  onMount(() => {
    refresh();
    // a phone that pairs or syncs shows up without reopening Settings
    timer = setInterval(() => { if (st?.running) refresh(); }, 5000);
  });
  onDestroy(() => clearInterval(timer));
</script>

<fieldset class="group" aria-label={t("ui.phone.legend")}>
  <legend>{t("ui.phone.legend")}</legend>
  <label class="check">
    <input type="checkbox" checked={st?.enabled ?? false} disabled={busy || !st} onchange={(e) => toggle(e.currentTarget.checked)} />
    {t("ui.phone.enable")}
  </label>
  <p class="hint">{t("ui.phone.hint")}</p>
  {#if st?.error}<p class="notice err" role="alert">{st.error}</p>{/if}
  {#if note}<p class="notice err" role="alert">{tm(note)}</p>{/if}

  {#if st?.running}
    {#if offer}
      <div class="pairing">
        {#if offer.svg}<div class="qr" aria-label={t("ui.phone.qr")}>{@html offer.svg}</div>{/if}
        <div>
          <p><b>{t("ui.phone.on_phone")}</b> {t("ui.phone.scan_before")}<i>{t("phone.pair.scan")}</i>{t("ui.phone.scan_after")}</p>
          <p class="hint">{t("ui.phone.cant_scan_before")}<i>{t("phone.pair.enter")}</i>{t("ui.phone.cant_scan_after")}</p>
          <code class="paircode">{offer.payload}</code>
          <p class="hint">{t("ui.phone.expires", { count: Math.round(offer.expires_in_sec / 60) })}</p>
        </div>
      </div>
    {:else}
      <button type="button" class="btn" data-action="pair" onclick={pair}>{t("ui.phone.pair")}</button>
    {/if}
    <Reachability live={offer !== null} />
    {#if st.fingerprint}<p class="hint">{t("ui.phone.fingerprint")} <code class="fp">{st.fingerprint.match(/.{1,4}/g)?.join(" ")}</code></p>{/if}
  {/if}

  {#if st && st.devices.length}
    <h3 class="sub">{t("ui.phone.paired")}</h3>
    <ul class="devices">
      {#each st.devices as d (d.device_id)}
        <li>
          <b>{d.name ?? d.device_id}</b>
          <span class="hint">{t("ui.phone.device_line", { when: when(d.last_upload_utc), sessions: d.events_received ?? 0, notes: d.notes_received ?? 0 })}</span>
          <button type="button" class="btn" onclick={() => unpair(d.device_id, d.name)}>{t("ui.phone.unpair")}</button>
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
