<script lang="ts">
  import { errText, pair, scan, type PhoneState } from "./phone";
  import { t } from "$shared/i18n.svelte";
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

<section class="screen" data-screen="pair" aria-label={t("phone.pair.title")}>
  <h1>{t("phone.pair.title")}</h1>
  {#if st.last_error}<p class="card err" role="alert">{errText(st.last_error)}</p>{/if}
  <p>{t("phone.pair.intro")}</p>
  <ol class="hint">
    <li>{t("phone.pair.step1_before")}<b>{t("ui.app.settings")}</b> → <b>{t("ui.phone.legend")}</b>{t("phone.pair.step1_after")}</li>
    <li>{t("phone.pair.step2")}</li>
    <li>{t("phone.pair.step3")}</li>
  </ol>
  <button type="button" class="btn primary block" data-action="scan" disabled={busy} onclick={doScan}>{t("phone.pair.scan")}</button>
  <p class="hint">{t("phone.pair.camera")}</p>
  {#if manual}
    <label class="field" for="paircode">{t("phone.pair.code_label")}</label>
    <textarea id="paircode" bind:value={code} placeholder="pipestory-pair:v1?h=…" autocapitalize="off" spellcheck="false"></textarea>
    <button type="button" class="btn primary block" data-action="pair" disabled={busy || !code.trim()} onclick={() => connect(code)}>{busy ? t("phone.pair.pairing") : t("phone.pair.pair")}</button>
  {:else}
    <button type="button" class="btn block" data-action="enter-code" onclick={() => (manual = true)}>{t("phone.pair.enter")}</button>
  {/if}
  {#if busy}<p role="status">{t("phone.pair.connecting")}</p>{/if}
  {#if msg}<p class="err" role="alert">{errText(msg)}</p>{/if}
  {#if msg && lastCode}<ReachHelp message={msg} onretry={busy ? undefined : () => connect(lastCode)} />{/if}
  <div class="card tint">
    <b>{t("phone.pair.private")}</b>
    <p class="hint">{t("phone.pair.private_hint")}</p>
  </div>
</section>
