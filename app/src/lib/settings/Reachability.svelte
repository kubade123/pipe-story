<script lang="ts">
  import { onDestroy, onMount } from "svelte";
  import { companionCheck, companionFixFirewall, companionOpenNetworkSettings, type Reachability } from "../companion";

  // `live`: re-check every 15 s (while a pairing code is on screen), so a phone's first
  // connection shows up here at once.
  let { live = false }: { live?: boolean } = $props();
  let r: Reachability | null = $state(null);
  let busy = $state(false);
  let msg = $state("");
  let timer: ReturnType<typeof setInterval> | undefined;

  async function check() {
    busy = true;
    msg = "";
    try {
      r = await companionCheck();
    } catch (e) {
      msg = String(e);
    } finally {
      busy = false;
    }
  }

  async function repair() {
    busy = true;
    msg = "";
    try {
      r = await companionFixFirewall();
      msg = "Windows Firewall now lets phones reach PipeStory on private networks.";
    } catch (e) {
      msg = String(e);
    } finally {
      busy = false;
    }
  }

  const icon = { ok: "✓", warn: "!", fail: "✗" } as const;

  onMount(() => {
    check();
    timer = setInterval(() => { if (live && !busy) check(); }, 15000);
  });
  onDestroy(() => clearInterval(timer));
</script>

<section class="reach" aria-label="Phone reachability">
  <div class="row">
    <h3 class="sub">Phone reachability</h3>
    <button type="button" class="btn" disabled={busy} onclick={check}>{busy ? "Checking…" : "Check again"}</button>
  </div>
  {#if r}
    <ul class="checks">
      {#each r.checks as c (c.id)}
        <li class="check {c.status}" data-check={c.id}>
          <span class="mark" aria-hidden="true">{icon[c.status]}</span>
          <div>
            <b>{c.title}</b>
            <p class="hint">{c.detail}</p>
            {#if c.fix === "repair_firewall"}
              <button type="button" class="btn primary" disabled={busy} onclick={repair}>Repair Windows Firewall</button>
              <span class="hint">Windows asks for permission once.</span>
            {:else if c.fix === "network_settings"}
              <button type="button" class="btn primary" onclick={() => companionOpenNetworkSettings()}>Open network settings</button>
              <span class="hint">Choose your Wi-Fi → Network profile type → <b>Private network</b>, then Check again.</span>
            {/if}
          </div>
        </li>
      {/each}
    </ul>
  {/if}
  {#if msg}<p class="hint" role="status">{msg}</p>{/if}
</section>

<style>
  .reach { margin-top: 12px; }
  .row { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; justify-content: space-between; }
  .checks { list-style: none; padding: 0; margin: 8px 0; display: grid; gap: 8px; }
  .check { display: flex; gap: 10px; align-items: flex-start; }
  .check p { margin: 2px 0 6px; }
  .mark { font-weight: 700; width: 1.4em; text-align: center; flex: none; }
  .ok .mark { color: var(--a-5); }
  .warn .mark { color: var(--a-2); }
  .fail .mark { color: var(--a-3); }
  .sub { font-size: 1rem; margin: 0; }
</style>
