<script lang="ts">
  // 0.16 Pause for PC + phone: pick what (PC + phone / phone only / PC only) and for how
  // long; Resume ends both. The phone's part applies at once, the PC hears it right away
  // when it can be reached (else on the next sync).
  import { pauseLine, setPause, type PauseScope, type PhoneState } from "./phone";
  import { t } from "$shared/i18n.svelte";

  let { state: st, onstate }: { state: PhoneState; onstate: (s: PhoneState) => void } = $props();
  let scope: PauseScope = $state("both");
  let busy = $state(false);
  const SCOPES: PauseScope[] = ["both", "phone", "pc"];
  const oldPc = $derived(st.pc_pause_supported === false);
  const pcPaused = $derived(Boolean(st.pc_pause?.paused));

  async function go(pause: boolean, minutes: number | null, which: PauseScope = scope) {
    busy = true;
    try {
      onstate(await setPause(which, pause, minutes));
    } finally {
      busy = false;
    }
  }
</script>

<div class="card" data-testid="phone-pause">
  <b>{t("phone.settings.pause")}</b>
  <p class="hint">{t("phone.settings.pause_hint")}</p>
  <p data-testid="pause-line">{pauseLine(st)}</p>
  {#if oldPc}<p class="hint" data-testid="pause-old-pc">{t("phone.pause.old_pc")}</p>{/if}
  {#if st.paused || pcPaused}
    <button type="button" class="btn primary" data-action="resume" disabled={busy} onclick={() => go(false, null, "both")}>{t("ui.pause.resume")}</button>
  {/if}
  {#if !(st.paused && pcPaused)}
    {#if st.paired && !oldPc}
      <div class="scopes" role="radiogroup" aria-label={t("ui.pause.scope_label")}>
        {#each SCOPES as s (s)}
          <button type="button" role="radio" class="chip" aria-checked={scope === s} data-scope={s} onclick={() => (scope = s)}>{t(`ui.pause.scope_${s}`)}</button>
        {/each}
      </div>
    {/if}
    <div class="row">
      <button type="button" class="btn" data-action="pause15" disabled={busy} onclick={() => go(true, 15, st.paired && !oldPc ? scope : "phone")}>{t("ui.health.pause15")}</button>
      <button type="button" class="btn" data-action="pause60" disabled={busy} onclick={() => go(true, 60, st.paired && !oldPc ? scope : "phone")}>{t("ui.health.pause60")}</button>
      <button type="button" class="btn" data-action="pause" disabled={busy} onclick={() => go(true, null, st.paired && !oldPc ? scope : "phone")}>{t("ui.health.pause_forever")}</button>
    </div>
  {/if}
</div>

<style>
  .scopes { display: flex; gap: 6px; flex-wrap: wrap; margin: 8px 0; }
  .chip { border: 1px solid var(--rule-2); background: none; color: var(--ink); border-radius: 999px; padding: 4px 12px; font: inherit; font-size: 14px; }
  .chip[aria-checked="true"] { background: var(--accent-soft); border-color: var(--rail); font-weight: 600; }
  .row { display: flex; gap: 8px; flex-wrap: wrap; margin-top: 6px; }
</style>
