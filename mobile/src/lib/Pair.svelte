<script lang="ts">
  import { pair, scan, type PhoneState } from "./phone";
  import ReachHelp from "./ReachHelp.svelte";

  let { state: st, onpaired }: { state: PhoneState; onpaired: (s: PhoneState) => void } = $props();
  let code = $state("");
  let manual = $state(false);
  let busy = $state(false);
  let msg = $state("");
  let lastCode = $state("");

  async function connect(c: string) {
    busy = true;
    msg = "";
    lastCode = c.trim();
    try {
      onpaired(await pair(c.trim()));
    } catch (e) {
      msg = String(e).replace(/^Error: /, "");
    } finally {
      busy = false;
    }
  }

  async function doScan() {
    msg = "";
    try {
      const r = await scan();
      await connect(r.code);
    } catch (e) {
      msg = String(e).replace(/^Error: /, "");
    }
  }
</script>

<section class="screen" data-screen="pair" aria-label="Pair with your PC">
  <h1>Pair with your PC</h1>
  {#if st.last_error}<p class="card err" role="alert">{st.last_error}</p>{/if}
  <p>PipeStory on your PC writes the episodes. This phone reads them, sends your notes and, if you allow it, how long you used each app.</p>
  <ol class="hint">
    <li>On the PC: PipeStory → <b>Settings</b> → <b>Phone companion</b> → turn it on.</li>
    <li>Keep this phone on the same Wi-Fi as the PC.</li>
    <li>Scan the QR code the PC shows.</li>
  </ol>
  <button type="button" class="btn primary block" disabled={busy} onclick={doScan}>Scan the QR code</button>
  <p class="hint">The camera is used only to read the code.</p>
  {#if manual}
    <label class="field" for="paircode">Pairing code (the text under the QR code)</label>
    <textarea id="paircode" bind:value={code} placeholder="pipestory-pair:v1?h=…" autocapitalize="off" spellcheck="false"></textarea>
    <button type="button" class="btn primary block" disabled={busy || !code.trim()} onclick={() => connect(code)}>{busy ? "Pairing…" : "Pair"}</button>
  {:else}
    <button type="button" class="btn block" onclick={() => (manual = true)}>Enter code instead</button>
  {/if}
  {#if busy}<p role="status">Connecting to your PC…</p>{/if}
  {#if msg}<p class="err" role="alert">{msg}</p>{/if}
  {#if msg && lastCode}<ReachHelp message={msg} onretry={busy ? undefined : () => connect(lastCode)} />{/if}
  <div class="card tint">
    <b>Private by design.</b>
    <p class="hint">The phone talks only to your PC, over your own network, and checks the PC's certificate fingerprint from the code. No cloud, no account.</p>
  </div>
</section>
